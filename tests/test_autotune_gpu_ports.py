"""Settings that follow the machine, graphics cards, open ports, bounded disk scan,
docker volumes kept, ollama at work never called idle."""
import json
import time
import types
from pathlib import Path

import psutil
import pytest

from macmon_core import aegis, autotune, disk, docker_mgr, gpu, network, notices, security, sentinel

REAL_PROFILE, REAL_CARDS = autotune.profile, gpu.cards      # conftest replaces both for every test
LAPTOP = {"cores": 8, "ram_gb": 8.6, "swap_gb": 2.0, "disk_gb": 250}
STATION = {"cores": 12, "ram_gb": 67.4, "swap_gb": 50.5, "disk_gb": 50.4}


class TestAutotune:
    def test_a_workstation_gets_wider_lines_than_a_laptop(self):
        a, b = REAL_PROFILE(LAPTOP), REAL_PROFILE(STATION)
        for k in ("swap_used_gb", "swap_critical_gb", "ram_pct", "ai_fleet", "swarm_min", "vm_gb"):
            assert b[k] > a[k], k
        assert a["swap_used_gb"] < 6 and b["swap_critical_gb"] > 0.75 * STATION["swap_gb"]

    @pytest.mark.parametrize("ram", [1, 2, 4, 8, 16, 32, 64, 128, 512])
    def test_the_lines_stay_sane_on_any_size(self, ram):
        p = REAL_PROFILE({"cores": 4, "ram_gb": ram, "swap_gb": 0, "disk_gb": 100})
        assert 88 <= p["ram_pct"] <= 95 and p["ram_critical"] < p["ram_pct"]
        assert 2 <= p["swap_used_gb"] < p["swap_critical_gb"]

    def test_unreadable_hardware_keeps_the_defaults(self):
        p = REAL_PROFILE({"cores": 1, "ram_gb": 0.0, "swap_gb": 0.0, "disk_gb": 0.0})
        assert "ram_pct" not in p and "disk_free_gb" not in p
        assert all(p[k] == sentinel.DEFAULTS[k] for k in p)

    def test_every_line_is_a_known_setting_and_nothing_is_switched_on(self):
        p = REAL_PROFILE(STATION)
        assert set(p) <= set(sentinel.DEFAULTS)
        assert not any(isinstance(v, bool) or k.startswith("auto_") for k, v in p.items())

    def test_what_somebody_wrote_wins(self, tmp_path, monkeypatch):
        monkeypatch.setattr(autotune, "profile", lambda hw=None: {"ram_pct": 94.0, "ai_fleet": 26})
        monkeypatch.setattr(sentinel, "SYSTEM_CONF", tmp_path / "s.json")
        monkeypatch.setattr(sentinel, "CONF", tmp_path / "u.json")
        (tmp_path / "s.json").write_text(json.dumps({"ai_fleet": 5}))
        cfg = sentinel._conf()
        assert cfg["ram_pct"] == 94.0 and cfg["ai_fleet"] == 5
        (tmp_path / "u.json").write_text(json.dumps({"autotune": False}))
        assert sentinel._conf()["ram_pct"] == sentinel.DEFAULTS["ram_pct"]


CSV = ("0, NVIDIA GeForce RTX 3090, 97, 19559, 24576, 73, Not Active, Not Active\n"
       "1, NVIDIA GeForce RTX 3090, 14, 7101, 24576, 67, Not Active, Active\n"
       "2, Tesla, odd name, [N/A], 1, 2, [N/A], [N/A], [N/A]\n")
TEMPS = """
GPU 00000000:01:00.0
        GPU Shutdown Temp                 : 98 C
        GPU Slowdown Temp                 : 95 C
GPU 00000000:02:00.0
        GPU Slowdown Temp                 : N/A
"""


def _card(temp, limit=95.0, i=0, slowed=False):
    return {"i": i, "name": "RTX", "util": 50.0, "used_gb": 1.0, "total_gb": 24.0, "temp": temp, "limit": limit, "slowed": slowed}


class TestGpu:
    def test_parse(self):
        c = gpu.parse_nvidia(CSV)
        assert [x["i"] for x in c] == [0, 1, 2] and c[0]["temp"] == 73 and c[0]["used_gb"] == 20.5
        assert c[1]["slowed"] and not c[0]["slowed"]
        assert c[2]["name"] == "Tesla, odd name" and c[2]["temp"] is None and gpu.level(c[2]) == 0
        assert gpu.parse_limits(TEMPS) == [95.0, None]

    def test_level_follows_the_card_own_limit(self):
        assert [gpu.level(_card(t)) for t in (60, 89, 90, 94)] == [0, 0, 1, 2]
        assert gpu.level(_card(84, limit=83)) == 2 and gpu.level(_card(70, slowed=True)) == 1

    def test_one_odd_reading_rings_nothing_two_do(self):
        st = {}
        assert gpu.watch([_card(96)], st) == []
        assert [a[0] for a in gpu.watch([_card(96)], st)] == ["gpu_hot:0"]
        assert gpu.watch([_card(60)], st) == [] and gpu.watch([_card(96)], st) == []

    @pytest.mark.parametrize("answer", [[_card(50)], [], None])
    def test_a_card_that_stops_answering(self, answer):
        st = {}
        gpu.watch([_card(50), _card(50, i=1)], st)
        assert gpu.watch(answer, st) == []
        assert [a[0] for a in gpu.watch(answer, st)] == ["gpu_lost"]
        assert gpu.watch([_card(50), _card(50, i=1)], st) == [] and st["gone"] == 0

    def test_a_removed_card_is_forgotten_after_a_day(self):
        st = {"n": 2}
        for _ in range(1440):
            gpu.watch([_card(50)], st)
        assert st["n"] == 1 and gpu.watch([_card(50)], st) == []

    def test_no_driver_no_card(self, monkeypatch):
        monkeypatch.setattr(gpu, "_smi", lambda: None)
        monkeypatch.setattr(gpu, "_amd", lambda root="/": [])
        assert REAL_CARDS() == []

    def test_a_dead_driver_is_not_no_card(self, monkeypatch):
        monkeypatch.setattr(gpu, "_smi", lambda: "nvidia-smi")
        monkeypatch.setattr(gpu, "_amd", lambda root="/": [])
        assert REAL_CARDS(run=lambda argv: (9, "NVIDIA-SMI has failed")) is None
        assert gpu.health_rows(None)[0]["status"] == "warn"

    def test_a_sleeping_laptop_card_is_left_asleep_and_not_lost(self, monkeypatch):
        monkeypatch.setattr(sentinel, "IS_LINUX", True)
        monkeypatch.setattr(sentinel, "IS_MAC", False)
        monkeypatch.setattr(sentinel, "IS_WINDOWS", False)
        monkeypatch.setattr(gpu, "nvidia_asleep", lambda root="/": True)
        astate = {"_gpu": {"n": 1}}
        for _ in range(3):
            assert sentinel._gpu_sample(astate, 1) == ([], [])

    def test_sampler_turns_a_lost_card_into_a_finding(self, monkeypatch):
        for k, v in (("IS_LINUX", True), ("IS_MAC", False), ("IS_WINDOWS", False)):
            monkeypatch.setattr(sentinel, k, v)
        astate = {"_gpu": {"n": 2}}
        sentinel._gpu_sample(astate, 1)
        _, found = sentinel._gpu_sample(astate, 2)
        assert [f.key for f in found] == ["gpu_lost"] and found[0].level == "critical"

    @pytest.mark.parametrize("lang", ["fr", "en"])
    def test_notices_are_plain(self, lang):
        st = {"n": 2, "gone": 1, "hot": {"0": 1}}
        for _key, title, msg, _cd in gpu.watch([_card(96)], st):
            n = notices.compose(f"AegisForge: {title}", msg, lang)
            assert "aegis" not in n.body.lower() and "nvidia" not in n.body.lower() and n.page == "overview"
            assert n.title != title


def test_amd_from_sysfs(tmp_path):
    d = tmp_path / "sys/class/drm/card0/device"
    (d / "hwmon/hwmon3").mkdir(parents=True)
    for name, text in {"vendor": "0x1002", "mem_info_vram_used": "4000000000", "mem_info_vram_total": "16000000000",
                       "gpu_busy_percent": "42", "hwmon/hwmon3/temp1_input": "61000", "hwmon/hwmon3/temp1_crit": "100000"}.items():
        (d / name).write_text(text + "\n")
    assert gpu._amd(str(tmp_path)) == [{"i": 0, "name": "AMD GPU", "util": 42.0, "used_gb": 4.0, "total_gb": 16.0,
                                       "temp": 61.0, "limit": 100.0, "slowed": False}]


class TestOllama:
    HEAD = "NAME  ID  SIZE  PROCESSOR  CONTEXT  UNTIL\n"

    def _status(self, monkeypatch, line, mac=False):
        monkeypatch.setattr(sentinel, "IS_MAC", mac)
        monkeypatch.setattr(sentinel, "_run", lambda *a, **k: types.SimpleNamespace(returncode=0, stdout=self.HEAD + line))
        return sentinel._ollama_status([])

    def test_recent_runner_is_recognised(self):
        t = [{"pid": 7, "cmd": "/usr/local/lib/ollama/llama-server --model x"}, {"pid": 8, "cmd": "ollama serve"}]
        assert sentinel._ollama_runner_pids(t) == [7]

    def test_a_model_kept_on_purpose_is_left_alone(self, monkeypatch):
        o = self._status(monkeypatch, "qwen2.5:7b  845d  5.2 GB  100% GPU  16384  Forever   \n")
        assert o["gb"] == 5.2 and o["models"] == [] and o["ram_gb"] == 0

    @pytest.mark.parametrize("proc,mac,ram", [("100% GPU", False, 0.0), ("100% GPU", True, 10.0), ("100% CPU", False, 10.0),
                                              ("25%/75% CPU/GPU", False, 2.5)])
    def test_system_memory_only(self, monkeypatch, proc, mac, ram):
        assert self._status(monkeypatch, f"m:1  a  10 GB  {proc}  4096  4 minutes from now\n", mac)["ram_gb"] == ram


class TestPorts:
    def _conn(self, ip, port, pid):
        return types.SimpleNamespace(status="LISTEN", pid=pid, laddr=types.SimpleNamespace(ip=ip, port=port), raddr=())

    def test_reachable_first_one_row_per_program(self, monkeypatch):
        monkeypatch.setattr(psutil, "net_connections", lambda kind="tcp": [
            self._conn("127.0.0.1", 80, None), self._conn("0.0.0.0", 6380, None), self._conn("::", 6380, None),
            self._conn("127.0.0.1", 9104, None), self._conn("192.168.1.4", 9104, None)])
        monkeypatch.setattr(psutil, "process_iter", lambda *a, **k: [])
        rows = network.listeners()
        assert [(r["port"], r["exposed"]) for r in rows] == [(6380, True), (9104, True), (80, False)]

    def test_owner_named_from_the_option_that_opens_the_port(self):
        procs = [{"name": "relay", "cmd": "relay --listen 10.0.0.1:1111 --upstream 127.0.0.1:2222"},
                 {"name": "server", "cmd": "server --model x --port 2222"},
                 {"name": "docker-proxy", "cmd": "docker-proxy -proto tcp -host-ip 0.0.0.0 -host-port 6380"},
                 {"name": "sshd", "cmd": "sshd: /usr/sbin/sshd -D"}]
        got = {p: network._guess_owner(p, procs) for p in (1111, 2222, 6380, 22, 222, 638)}
        assert got[1111].startswith("relay") and got[2222].startswith("server") and got[6380].startswith("docker-proxy")
        assert got[22] == "sshd" and got[222] == "" and got[638] == ""


class TestDisk:
    def test_same_figures_as_one_walk(self, tmp_path):
        for a in range(5):
            for b in range(4):
                p = tmp_path / f"a{a}" / f"b{b}"
                p.mkdir(parents=True)
                (p / "f").write_bytes(b"x" * 5000 * (a + 1))
        e = {x["name"]: x for x in disk._disk_entries(tmp_path)}
        assert [e[f"a{i}"]["count"] for i in range(5)] == [4] * 5
        assert e["a4"]["size"] > e["a0"]["size"] and not any(x.get("partial") for x in e.values())

    def test_out_of_time_says_so(self, tmp_path):
        (tmp_path / "big/sub").mkdir(parents=True)
        t = time.monotonic()
        e = disk._disk_entries(tmp_path, budget_s=-1)
        assert e[0]["partial"] is True and time.monotonic() - t < 5


def test_docker_prune_keeps_volumes_unless_asked(monkeypatch):
    ran = []
    monkeypatch.setattr(docker_mgr, "run_cmd", lambda cmd, **k: ran.append(cmd) or ("", "", 0))
    monkeypatch.setattr(docker_mgr, "log_action", lambda *a, **k: None)
    monkeypatch.setattr(docker_mgr, "_docker_available", lambda: True)
    monkeypatch.setattr(docker_mgr, "confirm_action", lambda *a, **k: True)
    docker_mgr.run_docker(prune=True, yes=True)
    assert ran and not any("volume" in c for c in ran)
    docker_mgr.run_docker(prune=True, volumes=True, yes=True)
    assert ["docker", "volume", "prune", "-f"] in ran


def test_a_remote_tool_counts_once(monkeypatch):
    mem = types.SimpleNamespace(rss=1)
    ps = [types.SimpleNamespace(info={"pid": i, "name": "anydesk", "memory_info": mem}) for i in (1, 2)]
    monkeypatch.setattr(psutil, "process_iter", lambda *a, **k: ps)
    assert len(security._find_remote_tools()) == 1


def test_a_finished_calm_process_leaves_no_trace_in_the_state():
    from macmon_core import guard
    g = {"streak": {"5:1": 0, "6:1": 2}}
    table = [{"pid": p, "ct": 1, "cpu": 0.0, "rss": 0, "name": "x", "ppid": 1, "user": "u"} for p in (5, 6, 7)]
    guard.step(table, dict(guard.DEFAULTS, guard_mode="act"), g, now=1000.0, self_pids=set(), me="u")
    assert g["streak"] == {}


@pytest.mark.parametrize("waited,alert", [(20.0, False), (75.0, True), (None, True)])
def test_load_alert_needs_somebody_waiting(waited, alert):
    t = {"load": {"load1": 30.0, "ncpu": 12, "ratio": 2.5, "sustained": 5}, "topn": [],
         "psi": [] if waited is None else [{"cpu_some": waited}]}
    assert bool(aegis.detect_load(t, dict(sentinel.DEFAULTS))) is alert


def test_no_test_can_reach_the_real_screen():
    n = notices.compose("AegisForge: x", "y")
    assert notices.show(n) is False and not sentinel._conf().get("notify_cmd")


def test_privacy_outside_macos_lists_the_desktop_traces_and_spares_known_hosts(tmp_path, monkeypatch):
    from macmon_core import privacy
    monkeypatch.setattr(privacy, "IS_MAC", False)
    monkeypatch.setattr(privacy, "IS_WINDOWS", False)
    monkeypatch.setattr(privacy.Path, "home", classmethod(lambda cls: tmp_path))
    for v in ("XDG_DATA_HOME", "XDG_CACHE_HOME"):
        monkeypatch.delenv(v, raising=False)
    for f in (".local/share/recently-used.xbel", ".cache/thumbnails/normal/a.png", ".ssh/known_hosts", ".bash_history"):
        (tmp_path / f).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / f).write_text("x")
    traces = privacy._scan_all_traces()
    assert [t["name"] for t in traces] == ["Recent Files", "Thumbnails", "Bash History"]
    assert all(privacy._execute_wipe(t["action"], t) for t in traces)
    assert (tmp_path / ".ssh/known_hosts").read_text() == "x"
    assert not (tmp_path / ".cache/thumbnails").exists() and not (tmp_path / ".local/share/recently-used.xbel").exists()


def test_an_empty_temperature_header_is_not_an_overheating_machine(tmp_path):
    from macmon_core import linux_system
    base = "/sys/class/hwmon/hwmon1"
    files = {f"{base}/name": "nct6798\n"}
    for n, (label, raw) in enumerate((("SYSTIN", 41000), ("AUXTIN0", 127000), ("AUXTIN3", 104000), ("PCH", 0), ("X", -128000)), 1):
        files |= {f"{base}/temp{n}_label": label, f"{base}/temp{n}_input": str(raw), f"{base}/temp{n}_crit": "100000"}
    for name, text in files.items():
        p = tmp_path / name.lstrip("/")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    host = linux_system.Host(root=str(tmp_path), run=lambda a: (1, "", ""), which=lambda n: None)
    assert [t["label"] for t in linux_system.hwmon_temps(host)] == ["SYSTIN"]


def test_bigfiles_goes_through_the_other_volumes_below(tmp_path, monkeypatch):
    from macmon_core import disk
    a, b = tmp_path / "root", tmp_path / "elsewhere"
    for d in (a, b):
        d.mkdir()
        (d / "big.iso").write_bytes(b"x" * 20000)
    monkeypatch.setattr(disk, "_other_volumes", lambda base: [{"mp": str(b)}])
    cut = []
    assert {Path(f["path"]).parent for f in disk._scan_big_files(a, 9000, partial=cut)} == {a, b} and cut == []


def test_health_and_the_alerts_use_the_same_disk_line(monkeypatch):
    from macmon_core import health
    monkeypatch.setattr(sentinel, "_conf", lambda: {"disk_free_gb": 5.0})
    vol = {"mp": "/", "label": "/", "free": 6e9, "total": 28e9, "used_pct": 78.0, "tmpfs": False, "removable": False, "fs": "ext4", "also": [], "inode_pct": None, "inodes_free": None}
    from macmon_core import linux_vitals
    assert linux_vitals.health_rows([vol], health._alert_lines())[0]["status"] == "pass"


def test_a_closed_folder_is_unknown_not_empty(tmp_path, monkeypatch):
    from macmon_core import disk
    (tmp_path / "closed").mkdir()
    real = disk.os.scandir
    def scandir(p):
        if str(p).endswith("closed"):
            raise PermissionError(p)
        return real(p)
    monkeypatch.setattr(disk.os, "scandir", scandir)
    assert disk._disk_entries(tmp_path)[0]["denied"] is True


def test_adb_on_its_own_port_is_not_a_backdoor(monkeypatch):
    lsof = "COMMAND PID USER FD TYPE DEVICE SIZE/OFF NODE NAME\n" + "".join(
        f"{n} {p} me 9u IPv4 0x1 0t0 TCP 10.0.0.2:5{p}->10.0.0.9:5555 (ESTABLISHED)\n" for n, p in (("adb", 11), ("helper", 22)))
    monkeypatch.setattr(security, "run_cmd", lambda *a, **k: (lsof, "", 0))
    assert security._find_suspicious_connections() == ["PID 22 (helper) -> port 5555 (Android ADB / backdoor)"]
    conn = types.SimpleNamespace(raddr=types.SimpleNamespace(port=5555, ip="10.0.0.9"), pid=11)
    for name, hit in (("adb.exe", None), ("helper", (5555, security.SUSPICIOUS_PORTS[5555]))):
        monkeypatch.setattr(security.psutil, "Process", lambda pid, name=name: types.SimpleNamespace(name=lambda: name))
        assert security.psutil_port_hit(conn) == hit


def test_a_growing_swap_file_is_judged_in_gigabytes(monkeypatch):
    from macmon_core import health
    monkeypatch.setattr(health, "IS_LINUX", False)
    monkeypatch.setattr(sentinel, "_conf", lambda: {"swap_used_gb": 9.0, "swap_critical_gb": 12.0})
    for used, status in ((2.2e9, "pass"), (10e9, "warn"), (13e9, "fail")):
        monkeypatch.setattr(health.psutil, "swap_memory", lambda used=used: types.SimpleNamespace(percent=72.4, total=3.2e9, used=used))
        assert next(c for c in health._run_all_checks() if c["name"] == "Swap Usage")["status"] == status
