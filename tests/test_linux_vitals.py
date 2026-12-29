"""Linux volumes (space + inodes), memory stall / zram, the fast process table
and the Linux cleaner. Fake roots and temp dirs only; the one real /proc read
compares the fast table with psutil, on this very test process."""
import json
import os
import subprocess
import sys
import time
import types

import pytest

from macmon_core import aegis, health, linux_vitals as lv, sentinel

posix = pytest.mark.skipif(os.name != "posix", reason="POSIX file semantics")
linux = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="needs /proc")
GB = 10 ** 9

MOUNTINFO = r"""
20 1 259:2 / / rw,relatime shared:1 - ext4 /dev/disk0p2 rw
21 20 0:5 / /tmp rw,nosuid - tmpfs tmpfs rw,size=32g
22 20 259:4 / /persist rw - ext4 /dev/disk0p4 rw
23 20 259:4 /home /home rw - ext4 /dev/disk0p4 rw
24 20 259:4 /log /var/log rw - ext4 /dev/disk0p4 rw
25 20 0:30 / /run rw - tmpfs tmpfs rw
26 20 0:70 / /nas rw - cifs //server/share rw
27 20 259:1 / /boot/efi rw - vfat /dev/disk0p1 rw
28 20 0:88 / /persist/overlay/merged rw - overlay overlay rw
29 20 8:1 / /media/USB\040key rw - ext4 /dev/sda1 rw
"""


def _vfs(total_gb, free_gb, files=1000, ifree=900):
    bs = 4096
    return types.SimpleNamespace(f_frsize=bs, f_blocks=int(total_gb * GB / bs), f_bfree=int(free_gb * GB / bs),
                                 f_bavail=int(free_gb * GB / bs), f_files=files, f_favail=ifree)


def _root(tmp_path, mountinfo=MOUNTINFO, files=None):
    root = tmp_path / "root"
    for line in mountinfo.strip().splitlines():
        (root / line.split()[4].replace(r"\040", " ").lstrip("/")).mkdir(parents=True, exist_ok=True)
    for rel, text in {"proc/self/mountinfo": mountinfo, **(files or {})}.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    return str(root)


def _volumes(tmp_path, table, mountinfo=MOUNTINFO):
    root = _root(tmp_path, mountinfo)
    return lv.volumes(root, statvfs=lambda p: table[os.path.normpath("/" + os.path.relpath(p, root))])


TABLE = {"/": _vfs(50, 25), "/tmp": _vfs(32, 25), "/persist": _vfs(1800, 1200), "/media/USB key": _vfs(8, 0.01)}


# ── volumes ──────────────────────────────────────────────────────────────

@posix
def test_every_volume_once_bind_mounts_and_network_left_out(tmp_path):
    vols = {v["mp"]: v for v in _volumes(tmp_path, TABLE)}
    assert set(vols) == {"/", "/tmp", "/persist", "/media/USB key"}
    assert vols["/persist"]["label"] == "/persist (+ /home)" and "/home" in vols["/persist"]["also"]
    assert vols["/tmp"]["tmpfs"] and vols["/media/USB key"]["removable"]


@posix
def test_btrfs_subvolumes_are_one_volume_and_have_no_inode_figure(tmp_path):
    mi = ("20 1 0:31 /@ / rw - btrfs /dev/mapper/root rw\n"
          "21 20 0:32 /@home /home rw - btrfs /dev/mapper/root rw\n")
    vols = _volumes(tmp_path, {"/": _vfs(500, 100, files=0, ifree=0)}, mi)
    assert [v["label"] for v in vols] == ["/ (+ /home)"] and vols[0]["inode_pct"] is None
    assert lv.low_volumes(vols, {}) == {}


@posix
def test_the_reported_disk_is_the_fullest_one_and_is_named(tmp_path):
    vols = _volumes(tmp_path, dict(TABLE, **{"/persist": _vfs(1800, 60)}))
    low = lv.low_volumes(vols, sentinel.DEFAULTS)
    rec = lv.record(vols, low)
    assert rec["disk_vol"] == "/persist (+ /home)" and rec["disk_free_gb"] == 60.0       # not "/": 25 GB free
    assert rec["vol_low"] == [["/persist", "space", 1]]                                  # the full USB key is no alert
    # a system volume under disk_free_gb comes before a fuller but roomy one
    vols = _volumes(tmp_path, dict(TABLE, **{"/": _vfs(50, 12), "/persist": _vfs(1800, 200)}))
    assert lv.tightest(vols, lv.low_volumes(vols, {}))["mp"] == "/"


@posix
def test_inodes_full_while_space_looks_free(tmp_path):
    vols = _volumes(tmp_path, dict(TABLE, **{"/tmp": _vfs(32, 25, files=1000, ifree=0)}))
    low = lv.low_volumes(vols, {})
    assert low == {"/tmp|inodes": 2}
    rows = {r["name"]: r for r in lv.health_rows(vols)}
    assert rows["Inodes (file count)"]["status"] == "fail" and rows["Inodes (file count)"]["detail"].startswith("/tmp: 100%")
    assert rows["Disk Free /tmp"]["status"] == "pass"
    row = {"ts": time.time(), "swap_gb": 0, "ram": 10, **json.loads(json.dumps(lv.record(vols, low)))}
    found = [f for f in aegis.analyze([row], {}, time.time())]
    assert [(f.key, f.level) for f in found] == [("inodes:/tmp:critical", "critical")]
    assert "100% of the inodes" in found[0].msg and "25 GB look free" in found[0].msg


@posix
def test_hysteresis_a_level_is_left_five_points_lower(tmp_path):
    def at(pct, prev):
        vols = _volumes(tmp_path, dict(TABLE, **{"/tmp": _vfs(32, 25, files=1000, ifree=1000 - pct * 10)}))
        return lv.low_volumes(vols, {}, prev).get("/tmp|inodes", 0)
    assert [at(84, {}), at(85, {}), at(95, {})] == [0, 1, 2]
    assert at(82, {"/tmp|inodes": 1}) == 1 and at(79, {"/tmp|inodes": 1}) == 0
    assert at(91, {"/tmp|inodes": 2}) == 2 and at(88, {"/tmp|inodes": 2}) == 1
    assert at(82, {"/tmp|inodes": "junk"}) == 0


# ── memory stall, swap, zram ─────────────────────────────────────────────

SWAPS = "Filename Type Size Used Priority\n/dev/zram0 partition 49330008 28050020 100\n"
MM = "27844034560 10624743063 10803625984 0 1 2 3 4 5\n"


def _pressure(some, full):
    return f"some avg10=0.00 avg60={some} avg300=0.00 total=1\nfull avg10=0.00 avg60={full} avg300=0.00 total=1\n"


@posix
def test_idle_zram_swap_is_no_alert_a_stall_is(tmp_path):
    calm = _root(tmp_path / "a", files={"proc/swaps": SWAPS, "sys/block/zram0/mm_stat": MM,
                                        "proc/pressure/memory": _pressure(1.2, 0.4)})
    sw = lv.swap_info(calm)
    assert sw == {"zram_gb": 28.72, "zram_ram_gb": 10.8, "disk_gb": 0.0}
    assert not lv.swap_is_a_problem(28.7, 57, 6.0, lv.psi(calm), sw)
    assert lv.swap_is_a_problem(48.5, 96, 6.0, lv.psi(calm), sw)               # nearly exhausted: OOM is next
    row = lv.swap_row(int(28.7e9), int(50.5e9), calm)
    assert row["status"] == "pass" and "idle" in row["detail"] and "zram" in row["detail"]
    hot = _root(tmp_path / "b", files={"proc/swaps": SWAPS, "proc/pressure/memory": _pressure(40.0, 22.0)})
    assert lv.swap_is_a_problem(28.7, 57, 6.0, lv.psi(hot), sw)
    assert lv.swap_row(int(28.7e9), int(50.5e9), hot)["status"] == "warn"


@posix
def test_without_psi_the_old_rule_applies(tmp_path):
    root = _root(tmp_path)
    assert lv.psi(root) == {} and lv.memory_stalled({}) is None and lv.swap_row(1, 2, root) is None
    disk = {"zram_gb": 0.0, "zram_ram_gb": 0.0, "disk_gb": 7.0}
    assert lv.swap_is_a_problem(7.0, 50, 6.0, {}, disk) and not lv.swap_is_a_problem(5.0, 50, 6.0, {}, disk)
    # zram counts for the RAM it takes
    assert not lv.swap_is_a_problem(9.0, 50, 6.0, {}, {"zram_gb": 9.0, "zram_ram_gb": 3.0, "disk_gb": 0.0})


def test_stall_finding_needs_two_samples():
    now = time.time()
    row = lambda i, full: {"ts": now - 60 * i, "swap_gb": 1.0, "ram": 50.0, "psi": {"mem_full": full, "mem_some": full}}
    keys = lambda rows: [f.key for f in aegis.analyze(rows, {}, now)]
    assert keys([row(1, 0.0), row(0, 30.0)]) == []
    assert keys([row(1, 9.0), row(0, 30.0)]) == ["stall"]
    assert keys([row(1, 25.0), row(0, 30.0)]) == ["stall:critical"]


def test_swap_trend_line_follows_the_swap_size():
    now = time.time()
    rows = [{"ts": now - 60 * (4 - i), "swap_gb": 5.0 + 0.5 * i, "ram": 50.0} for i in range(5)]
    assert [f.key for f in aegis.analyze(rows, {}, now)] == ["swap_trend"]                 # 8 GB line
    assert aegis.analyze([dict(r, swap_total_gb=50.0) for r in rows], {}, now) == []       # 40 GB line: far away


@linux
def test_sampler_records_volumes_and_alerts_once(tmp_path, monkeypatch):
    for name in ("METRICS", "ASTATE", "SEQ", "CONF", "ALERTS_LOG"):
        monkeypatch.setattr(sentinel, name, tmp_path / name.lower())
    monkeypatch.setattr(sentinel, "MACMON_DIR", tmp_path)
    monkeypatch.setattr(sentinel, "SYSTEM_CONF", tmp_path / "none")
    monkeypatch.setattr(sentinel, "_prime_cpu_counters", lambda: None)
    monkeypatch.setattr(aegis, "scan", lambda: [])
    monkeypatch.setattr(sentinel, "_ollama_status", lambda t=None: {"gb": 0.0, "models": [], "busy": False})
    monkeypatch.setattr(sentinel, "_ping_rtt", lambda: None)
    monkeypatch.setattr(sentinel.psutil, "cpu_percent", lambda interval=None: 1.0)
    monkeypatch.setattr(sentinel, "load_average", lambda: (0.1, 0.1, 0.1))
    from macmon_core import linux_security
    monkeypatch.setattr(linux_security, "audit", lambda **k: {"checks": [], "score": 100, "coverage": "0/0"})
    vols = _volumes(tmp_path, dict(TABLE, **{"/tmp": _vfs(32, 25, files=1000, ifree=0)}))
    monkeypatch.setattr(lv, "volumes", lambda: vols)
    monkeypatch.setattr(lv, "psi", lambda: {"memory": {"some": 0.0, "full": 0.0}})
    monkeypatch.setattr(lv, "swap_info", lambda: {"zram_gb": 28.0, "zram_ram_gb": 9.0, "disk_gb": 0.0})
    monkeypatch.setattr(sentinel.psutil, "swap_memory", lambda: types.SimpleNamespace(used=28e9, total=50e9, percent=56.0))
    monkeypatch.setattr(sentinel.psutil, "virtual_memory", lambda: types.SimpleNamespace(percent=60.0))
    monkeypatch.setattr(sentinel, "_linux_vitals", REAL_LINUX_VITALS)
    notes = []
    monkeypatch.setattr(sentinel, "_notify", lambda t, m, u="normal": notes.append(t))
    sentinel.run_sample()
    sentinel.run_sample()
    assert notes == ["AegisForge: no room for new files"]           # once, and no "high swap" for idle zram
    rec = sentinel._load_tail(1)[-1]
    assert rec["disk_vol"] == "/" and rec["zram"] == [28.0, 9.0] and rec["psi"]["mem_full"] == 0.0
    vit = json.loads(sentinel._status_path().read_text())["vitals"]
    assert vit["disk_vol"] == "/" and vit["vol_low"] == [["/tmp", "inodes", 2]]


REAL_LINUX_VITALS = sentinel._linux_vitals      # taken at import, before conftest stubs it


# ── the fast process table ───────────────────────────────────────────────

@linux
def test_fast_table_agrees_with_psutil():
    import psutil
    child = subprocess.Popen([sys.executable, "-c", "while True: pass", "an arg", ""])
    try:
        time.sleep(0.3)
        from macmon_core import linux_proc
        primed = linux_proc.prime()
        time.sleep(0.5)
        rows = {p["pid"]: p for p in linux_proc.table(primed)}
        for pid in (os.getpid(), child.pid):
            p, r = psutil.Process(pid), rows[pid]
            assert (r["ppid"], r["name"], r["cmd"], r["exe"], r["user"]) == \
                (p.ppid(), p.name(), " ".join(p.cmdline()), p.exe(), p.username())
            assert abs(r["ct"] - p.create_time()) < 0.05 and r["rss"] > 0 and bool(r["tty"]) == bool(p.terminal())
        assert rows[child.pid]["cpu"] > 5                # a busy loop reads as busy, even on a loaded machine
        assert set(rows[child.pid]) == {"pid", "ppid", "name", "cmd", "exe", "ct", "cpu", "rss", "user", "status", "tty"}
    finally:
        child.kill()
        child.wait()


@posix
def test_fast_table_never_credits_a_reused_pid_and_reads_odd_names(tmp_path):
    from macmon_core import linux_proc
    d = tmp_path / "77"
    d.mkdir()

    def stat(start, ticks):
        f = ["S", "1", "1", "1", "0", "-1", "0", "0", "0", "0", "0", str(ticks), "0"] + ["0"] * 6 + [str(start), "0", "10"]
        (d / "stat").write_text(f"77 (we) ird (x) {' '.join(f)} 0 0\n")
    (d / "cmdline").write_bytes(b"prog\0--flag\0")
    stat(100, 0)
    primed = linux_proc.prime(str(tmp_path))
    time.sleep(0.05)
    stat(100, 50)
    row = linux_proc.table(primed, str(tmp_path), boot=1000.0)[0]
    assert row["name"] == "we) ird (x" and row["cmd"] == "prog --flag" and row["cpu"] > 0 and row["tty"] is None
    stat(999, 5000)
    assert linux_proc.table(primed, str(tmp_path), boot=1000.0)[0]["cpu"] == 0.0


# ── the cleaner ──────────────────────────────────────────────────────────

def _st(m, c, a):
    return types.SimpleNamespace(st_mtime=m, st_ctime=c, st_atime=a)


def test_age_never_trusts_mtime_alone():
    from macmon_core import linux_cleaner as lc
    now, day = 1_000_000_000.0, 86400
    assert lc.last_use(_st(now - 900 * day, now - 60, now - 900 * day), now) == now - 60     # just unpacked
    assert lc.last_use(_st(now + 900 * day, now - 40 * day, now - 50 * day), now) == now - 40 * day   # future mtime
    assert lc.last_use(_st(now + day, now + day, now + day), now) == now                     # no usable stamp: not old


@linux
def test_scan_offers_idle_caches_whole_and_never_an_open_one(tmp_path, monkeypatch):
    from macmon_core import linux_cleaner as lc
    cache = tmp_path / "cache"
    for rel in ("mpv/a.bin", "mpv/sub/b.bin", "held/c.bin", "held/d.bin", "huggingface/m.bin", "thumbnails/normal/x.png",
                "cwd/e.bin"):
        p = cache / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x" * 100)
    monkeypatch.setattr(lc, "KNOWN_CACHES", {"mpv", "held", "cwd"})
    monkeypatch.setenv("XDG_CACHE_HOME", str(cache))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setattr(lc.Path, "home", classmethod(lambda c: tmp_path / "home"))
    assert lc.scan(temp_dirs=[]) == []                                     # everything is fresh
    later = time.time() + 40 * 86400                                       # 40 days on, nothing touched since
    child = subprocess.Popen(["sleep", "30"], cwd=cache / "cwd")           # a working directory counts as in use
    try:
        with open(cache / "held/c.bin", "rb"):
            res = {r["name"].split(" (")[0]: r for r in lc.scan(now=later, temp_dirs=[])}
            assert res["Application caches"]["paths"] == [str(cache / "mpv")] and res["Application caches"]["size"] == 200
            assert res["Thumbnails"]["paths"] == [str(cache / "thumbnails/normal/x.png")]
            # opened between the preview and the clean
            assert lc.still_idle([str(cache / "held"), str(cache / "mpv")]) == [str(cache / "mpv")]
    finally:
        child.kill()
        child.wait()


@linux
def test_a_truncated_walk_offers_nothing_it_did_not_finish(tmp_path, monkeypatch):
    from macmon_core import linux_cleaner as lc
    (tmp_path / "big").mkdir()
    for i in range(20):
        (tmp_path / "big" / str(i)).write_text("x")
    monkeypatch.setattr(lc, "MAX_ENTRIES", 10)
    monkeypatch.setattr(lc, "KNOWN_CACHES", {"big"})
    assert lc.idle_caches(lc.OpenFiles("/nonexistent"), time.time() + 90 * 86400, tmp_path) == ([], True)


@linux
def test_old_temp_files_skip_live_folders_and_locks(tmp_path):
    from macmon_core import linux_cleaner as lc
    for rel in ("old.txt", "job/part", "run.lock", ".hidden/x"):
        p = tmp_path / rel
        p.parent.mkdir(exist_ok=True)
        p.write_text("x")
    child = subprocess.Popen(["sleep", "30"], cwd=tmp_path / "job")
    try:
        res = lc.scan(now=time.time() + 10 * 86400, temp_dirs=[tmp_path])
        mine = [p for r in res if r["name"].startswith("Temporary files") for p in r["paths"]]
        assert mine == [str(tmp_path / "old.txt")]
    finally:
        child.kill()
        child.wait()


@posix
def test_root_owned_places_are_reported_not_offered(tmp_path, monkeypatch):
    from macmon_core import linux_cleaner as lc
    (tmp_path / "var/cache/apt/archives").mkdir(parents=True)
    (tmp_path / "var/cache/apt/archives/x.deb").write_bytes(b"x" * 9000)
    (tmp_path / "var/cache/apt/archives/lock").write_text("")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("HOME", str(tmp_path))
    rows = lc.report_only(str(tmp_path))
    assert [(r["name"], r["count"], r["command"]) for r in rows] == [("APT package archives", 1, "aegis clean --system")]


# ── disk walkers stay on one volume ──────────────────────────────────────

@posix
def test_disk_walk_stops_at_another_device(tmp_path, monkeypatch):
    from macmon_core import disk
    for d in ("here", "other"):
        (tmp_path / d).mkdir()
        (tmp_path / d / "f").write_bytes(b"x" * 1000)
    real = os.lstat
    monkeypatch.setattr(disk, "IS_LINUX", True)
    monkeypatch.setattr(disk.os, "lstat", lambda p, **k: types.SimpleNamespace(st_dev=-1, st_mode=real(p).st_mode)
                        if str(p).endswith("other") else real(p, **k))
    assert [e["name"] for e in disk._disk_entries(tmp_path)] == ["here"]
    assert [os.path.basename(os.path.dirname(f["path"])) for f in disk._scan_big_files(tmp_path, 10)] == ["here"]


@linux
def test_health_names_volumes_and_inodes(monkeypatch):
    monkeypatch.setattr(health, "_check_docker_usage", lambda: None)
    monkeypatch.setattr(health, "_estimate_node_modules", lambda: 0)
    monkeypatch.setattr(health, "_get_last_clean_time", lambda: None)
    names = [c["name"] for c in health._run_all_checks()]
    assert names.count("Disk Free Space") == 1 and "Swap Usage" in names


@posix
def test_open_files_on_a_network_disk_are_never_asked_about(tmp_path, monkeypatch):
    """A NAS that is slow or switched off froze the cleaner: one stat per file
    another program holds open there."""
    from macmon_core import linux_cleaner as lc
    nas, local = tmp_path / "my nas", tmp_path / "local"
    nas.mkdir()
    local.mkdir()
    (tmp_path / "proc/7/fd").mkdir(parents=True)
    (tmp_path / "proc/self").mkdir()
    (tmp_path / "proc/self/mounts").write_text(f"//srv/x {str(nas).replace(' ', chr(92) + '040')} cifs rw 0 0\n")
    (tmp_path / "proc/7/fd/3").symlink_to(nas)
    (tmp_path / "proc/7/fd/4").symlink_to(local)
    asked, real = [], os.stat
    monkeypatch.setattr(lc.os, "stat", lambda p, *a, **k: asked.append(str(p)) or real(p, *a, **k))
    o = lc.OpenFiles(str(tmp_path / "proc"))
    monkeypatch.undo()
    assert [a[-1] for a in asked if "/7/fd/" in a] == ["4"]
    assert o.holds(str(nas)) and o.holds(str(local))        # both still count as in use
