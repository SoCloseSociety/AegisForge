"""`aegis checkup`, and what `aegis clean` offers for browsers, applications and shortcuts."""
import os
import subprocess
import sys
import time

import pytest

from macmon_core import app_api, checkup, cleaner, gc, linux_cleaner

linux = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux")
OLD = time.time() - 3600


class Nothing:
    def holds(self, path, st=None):
        return False


class Holds(Nothing):
    def __init__(self, *paths):
        self.paths = {str(p) for p in paths}

    def holds(self, path, st=None):
        return path in self.paths


def _f(p, size=5000, when=OLD):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x" * size)
    os.utime(p, (when, when))
    return p


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    for v in ("XDG_CACHE_HOME", "XDG_DATA_HOME", "XDG_CONFIG_HOME"):
        monkeypatch.delenv(v, raising=False)
    return tmp_path


@linux
def test_only_cache_folders_of_a_browser_are_offered(home):
    prof = home / ".config/google-chrome/Default"
    for keep in ("Cookies", "History", "Login Data", "Local Storage/leveldb/1", "Service Worker/CacheStorage/a/b"):
        _f(prof / keep)
    _f(prof / "GPUCache/data_0")
    _f(home / ".cache/google-chrome/Default/Cache/Cache_Data/f")
    _f(home / ".cache/google-chrome/Default/Code Cache/js/f")
    (r,) = linux_cleaner.program_caches(Nothing(), time.time(), home)
    assert r["name"] == "Chrome cache" and not r["busy"]
    assert sorted(os.path.relpath(p, home) for p in r["paths"]) == [
        ".cache/google-chrome/Default/Cache", ".cache/google-chrome/Default/Code Cache",
        ".config/google-chrome/Default/GPUCache"]


@linux
@pytest.mark.parametrize("how", ["profile open", "file open", "just written"])
def test_a_running_program_keeps_its_cache(home, how):
    f = _f(home / ".config/App/Cache/f", when=time.time() if how == "just written" else OLD)
    _f(home / ".config/App/Local Storage/x")
    held = {"profile open": Holds(home / ".config/App"), "file open": Holds(f), "just written": Nothing()}[how]
    (r,) = linux_cleaner.program_caches(held, time.time(), home)
    assert r["busy"] is True


@linux
def test_busy_is_reported_and_closed_is_offered(home, monkeypatch):
    _f(home / ".cache/chromium/Default/Cache/f")
    names = lambda rows: [r["name"] for r in rows]  # noqa: E731
    assert "Chromium cache" in names(linux_cleaner.scan(temp_dirs=[]))
    assert "Chromium cache" not in names(linux_cleaner.report_only(str(home)))
    os.utime(home / ".cache/chromium/Default/Cache/f")
    assert "Chromium cache" not in names(linux_cleaner.scan(temp_dirs=[]))
    assert "Chromium cache" in names(linux_cleaner.report_only(str(home)))


@linux
def test_a_folder_named_cache_elsewhere_is_not_an_application(home):
    _f(home / ".config/mytool/Cache/precious")
    assert linux_cleaner.program_caches(Nothing(), time.time(), home) == []


@linux
def test_a_cache_behind_a_link_is_never_followed(home):
    _f(home / "Pictures/photo.jpg")
    (home / ".config/App/Local Storage").mkdir(parents=True)
    (home / ".config/App/Cache").symlink_to(home / "Pictures")
    assert linux_cleaner.program_caches(Nothing(), time.time(), home) == []


@linux
def test_broken_shortcuts(home):
    apps = home / ".local/share/applications"
    apps.mkdir(parents=True)

    def entry(name, line, kind="Application"):
        (apps / f"{name}.desktop").write_text(f"[Desktop Entry]\nType={kind}\nName={name}\n{line}\n")
    entry("gone", "Exec=/opt/gone/app %U")
    entry("gone-name", "Exec=env A=1 no-such-program-here --x")
    entry("alive", "Exec=/bin/sh -c true")
    entry("alive-name", "Exec=sh")
    entry("unplugged", "Exec=/media/me/usb/app")
    entry("link", "URL=https://example.org", "Link")
    entry("empty", "")
    (home / "bin").mkdir()
    entry("variable", "Exec=$UNSET_FOR_TEST/app")
    got = [os.path.basename(p) for p in linux_cleaner.broken_shortcuts(home)]
    assert got == ["gone-name.desktop", "gone.desktop"]


@linux
def test_installers_in_downloads_are_only_reported(home, monkeypatch):
    f = _f(home / "Downloads/setup.iso")
    monkeypatch.setattr(linux_cleaner, "last_use", lambda st, now: now - 40 * 86400)
    row = next(r for r in linux_cleaner.report_only(str(home)) if r["name"].startswith("Installers"))
    assert row["count"] == 1
    assert all(str(f) not in r["paths"] for r in linux_cleaner.scan(temp_dirs=[]))


@linux
def test_gc_leaves_a_cache_that_runs_a_program(home, monkeypatch):
    d = home / ".npm"
    d.mkdir()
    p = subprocess.Popen(["sleep", "30"], cwd=d)
    try:
        gone = []
        monkeypatch.setattr(gc, "_trash_or_rm", lambda path, permanent: gone.append(path))
        time.sleep(0.2)
        gc._delete_paths([str(d)], False)
        assert gone == []
    finally:
        p.kill()
        p.wait()


def test_the_page_lists_package_caches_unticked_and_once(tmp_path, monkeypatch):
    monkeypatch.setattr(cleaner, "_scan_all", lambda progress=None: [
        {"name": "Old", "size": 10, "count": 1, "paths": [str(tmp_path / "caches/pip/x")]}])
    monkeypatch.setattr(cleaner, "not_touched", lambda: [{"name": "Chrome cache", "size": 5, "command": "close it"}])
    monkeypatch.setattr(gc, "package_caches", lambda: [
        {"name": n, "size": 7, "count": 1, "paths": [str(tmp_path / p)]} for n, p in (("npm", ".npm"), ("pip", "caches/pip"))])
    r = app_api.Api().clean_scan()
    assert [(c["name"], c["optional"]) for c in r["categories"]] == [("Old", False), ("npm", True)]
    assert r["kept"][0]["name"] == "Chrome cache" and r["kept"][0]["how"] == "close it"


def test_checkup_orders_by_seriousness_and_admits_a_failure():
    def boom():
        raise OSError("no")
    row = lambda lv: {"summary": lv, "todo": [{"level": lv, "what": lv, "how": "x"}]}  # noqa: E731
    r = checkup.report((("a", "A", lambda: row("info")), ("b", "B", lambda: row("fail")), ("c", "C", boom),
                        ("d", "D", lambda: row("warn"))))
    assert [t["level"] for t in r["todo"]] == ["fail", "warn", "info"]
    assert r["failed"] == ["c"] and "OSError" in r["parts"]["c"]["error"]


def test_checkup_keeps_what_a_part_prints_out_of_the_json(capsys, monkeypatch):
    import json

    from macmon_core.utils import console

    def talks():
        console.print("Chrome is running")
        return {"summary": "ok", "todo": []}
    monkeypatch.setattr(checkup.report, "__defaults__", ((("a", "A", talks),),))
    assert checkup.run_checkup(json_out=True) == 0
    assert json.loads(capsys.readouterr().out)["parts"]["a"]["notes"] == ["Chrome is running"]


def test_checkup_shows_the_evidence(monkeypatch):
    from macmon_core import linux_security, security, windows_security
    found = {"name": "Suspicious Connections", "status": "fail", "detail": "1 found", "items": ["PID 9 (x) -> port 4444"]}
    for mod in (linux_security, windows_security):
        monkeypatch.setattr(mod, "audit", lambda: {"score": 70, "findings": [found]})
    monkeypatch.setattr(security, "_security_checks", lambda progress=None: (70, [found]))
    assert checkup._security()["todo"][0]["items"] == ["PID 9 (x) -> port 4444"]


@pytest.mark.parametrize("part", ["security", "startup"])
def test_checkup_parts_read_this_system(part):
    r = checkup.report(tuple(p for p in checkup.PARTS if p[0] == part))
    assert r["failed"] == [], r["parts"]


def test_a_test_cannot_trash_a_real_file():
    with pytest.raises(AssertionError, match="tried to remove"):
        import shutil
        shutil.rmtree(os.path.join(os.path.dirname(__file__), "no-such-folder"))


# ── browsers that are open, shortcuts, installers, Trash on macOS and Windows ──

def _lnk(path, drive_type=3, flags=0x3, unicode=True):
    import struct
    head = struct.pack("<I16sI", 0x4C, b"", flags).ljust(0x4C, b"\0")
    ids = struct.pack("<H", 4) + b"\0\0\0\0" if flags & 1 else b""
    vol = struct.pack("<4I", 0x11, drive_type, 0, 0x10) + b"\0"
    header = 0x24 if unicode else 0x1C
    ansi = path.encode("ascii", "replace") + b"\0"
    base = header + len(vol)
    wide = base + len(ansi) + 1
    info = [0, header, 1, header, base, 0, base + len(ansi)] + ([wide, wide] if unicode else [])
    body = struct.pack(f"<{len(info)}I", *info) + vol + ansi + b"\0" + (path.encode("utf-16-le") + b"\0\0" if unicode else b"")
    return head + ids + body


def test_shortcut_target_reads_plain_programs_only():
    from macmon_core.windows_system import shortcut_target
    assert shortcut_target(_lnk("C:\\Apps\\Été\\a.exe")) == "C:\\Apps\\Été\\a.exe"
    assert shortcut_target(_lnk("C:\\Apps\\a.exe", unicode=False)) == "C:\\Apps\\a.exe"
    assert shortcut_target(_lnk("C:\\Apps\\a.exe", flags=0x2)) == "C:\\Apps\\a.exe"
    assert shortcut_target(_lnk("E:\\a.exe", drive_type=2)) is None          # USB stick
    assert shortcut_target(_lnk("Z:\\a.exe", drive_type=4)) is None          # network
    assert shortcut_target(_lnk("C:\\a.exe", flags=0x1003)) is None          # installer shortcut
    assert shortcut_target(_lnk("C:\\a.exe", flags=0x1)) is None             # Store, Control Panel
    good = _lnk("C:\\Apps\\a.exe")
    for n in range(len(good)):                                               # truncated: never an exception
        shortcut_target(good[:n])


def test_a_shortcut_is_broken_only_when_the_program_is_surely_gone(tmp_path, monkeypatch):
    from macmon_core import windows_system as w
    from macmon_core.windows_security import Host
    for name, target in (("gone", "C:\\gone.exe"), ("here", "C:\\here.exe"), ("drive", "D:\\x.exe"), ("denied", "C:\\denied.exe")):
        (tmp_path / f"{name}.lnk").write_bytes(_lnk(target))
    (tmp_path / "note.txt").write_text("x")
    h = Host(env={}, exists=lambda p: p in ("C:\\", "C:\\here.exe"))
    monkeypatch.setattr(w, "_really_absent", lambda p: p != "C:\\denied.exe")
    assert [os.path.basename(p) for p in w.broken_shortcuts(h, [str(tmp_path)])] == ["gone.lnk"]


def test_an_open_browser_keeps_its_cache_and_the_folder_around_it(tmp_path, monkeypatch):
    caches = tmp_path / "Caches"
    _f(caches / "Google/Chrome/f")
    _f(caches / "Google/Other/f")
    _f(caches / "app/f")
    row = {"name": "Chrome Cache", "size": 5000, "count": 1, "paths": [str(caches / "Google/Chrome")], "browser": "chrome"}
    for flag in ("IS_LINUX", "IS_WINDOWS"):
        monkeypatch.setattr(cleaner, flag, False)
    monkeypatch.setattr(cleaner, "_mac_browser_rows", lambda: [dict(row)])
    monkeypatch.setattr(cleaner, "_scan_system_junk", lambda: [])
    monkeypatch.setattr(cleaner, "_scan_app_caches", lambda: [])
    monkeypatch.setattr(cleaner, "cache_dirs", lambda: [caches])
    monkeypatch.setattr(cleaner, "_old_installers", lambda: [])
    monkeypatch.setattr(cleaner, "_trash_size", lambda: [])
    monkeypatch.setattr(cleaner, "_held", None)
    running = {"chrome"}
    monkeypatch.setattr(cleaner, "_running_browsers", lambda names: running & set(names))
    offered = [p for r in cleaner._scan_all() for p in r["paths"]]
    assert offered == [str(caches / "app")]
    assert [r["name"] for r in cleaner.not_touched()] == ["Chrome Cache"]
    running.clear()
    assert str(caches / "Google/Chrome") in [p for r in cleaner._scan_all() for p in r["paths"]]
    assert cleaner.not_touched() == []
    running.add("chrome")                                                    # started after the preview
    assert cleaner._execute_clean([dict(row)]) == 0
    assert (caches / "Google/Chrome/f").exists()


def test_old_installers_are_reported(tmp_path, monkeypatch):
    monkeypatch.setattr(cleaner, "INSTALLERS", (".dmg",))
    _f(tmp_path / "old.dmg")
    _f(tmp_path / "photo.jpg")
    assert cleaner._old_installers(tmp_path) == []
    row = cleaner._old_installers(tmp_path, now=time.time() + 40 * 86400)[0]
    assert row["count"] == 1 and "Downloads" in row["name"]


@linux
def test_a_backup_kept_among_the_caches_is_not_a_cache(home):
    old = time.time() - 90 * 86400
    for d in ("tool-backup-20261120T142835Z", "panel-20261124T003741Z", "x.bak", "mpv", "folder-old", "goldendict"):
        _f(home / ".cache" / d / "f", when=old)
    now = time.time() + 60 * 86400          # ctime cannot be set back
    got = [os.path.basename(p) for p, _ in linux_cleaner.idle_caches(Nothing(), now)[0]]
    assert got == ["goldendict", "mpv"]


@linux
def test_work_kept_among_the_caches_is_never_offered(home, monkeypatch):
    """Sixty days without a touch does not make someone's work a cache."""
    old, now = time.time() - 60 * 86400, time.time() + 60 * 86400
    for f in ("house-pass/scene/notes.md", "studio/a.mp4", "yarn/src/.git/HEAD", "node/wt/.git", "tagged/x", "faketag/x",
              "mpv/x"):
        _f(home / ".cache" / f, when=old)
    (home / ".cache/tagged/CACHEDIR.TAG").write_text("Signature: 8a477f597d28d172789f06886806bc55\n")
    (home / ".cache/faketag/CACHEDIR.TAG").write_text("mine\n")
    got = [os.path.basename(p) for p, _ in linux_cleaner.idle_caches(Nothing(), now)[0]]
    assert got == ["mpv", "tagged"]
    offered = [p for r in linux_cleaner.scan(temp_dirs=[], now=now) for p in r["paths"]]
    assert not [p for p in offered if any(w in p for w in ("house-pass", "studio", "yarn", "node", "faketag"))]
    tmp = home / "tmp"
    for f in ("clone/.git/HEAD", "clone/src/a.c", "job/part"):
        _f(tmp / f, when=old)
    monkeypatch.setattr(linux_cleaner, "_on_tmpfs", lambda d: False)
    temp = [r for r in linux_cleaner.scan(temp_dirs=[tmp], now=now) if r["name"].startswith("Temporary")]
    assert [os.path.basename(p) for r in temp for p in r["paths"]] == ["part"]


def test_mac_open_files_keep_their_folder(tmp_path):
    a, b, log = tmp_path / "a", tmp_path / "ab", tmp_path / "old.log"
    for p in (a / "f", b / "f", log):
        _f(p)
    rows = [{"name": "Caches", "size": 10000, "count": 2, "paths": [str(a), str(b)]},
            {"name": "Logs", "size": 5000, "count": 1, "paths": [str(log)], "guard": {"root": str(tmp_path)}}]
    idle, busy = cleaner._split_open(rows, sorted([str(a) + "/f"]))
    assert [r["paths"] for r in idle] == [[str(b)], [str(log)]] and busy[0]["paths"] == [str(a)]
    idle, busy = cleaner._split_open(rows, sorted([str(b) + "/"]))            # a running application's folder
    assert busy[0]["paths"] == [str(b)]
    idle, busy = cleaner._split_open(rows, None)                              # unknown: whole folders stay
    assert [r["name"] for r in idle] == ["Logs"] and busy[0]["count"] == 2


@pytest.mark.skipif(sys.platform == "darwin", reason="the creation date cannot be simulated there")
def test_old_temp_folders_go_whole_or_not_at_all(tmp_path, monkeypatch):
    for f in ("dead/x/1", "dead/2", "half/1", "half/2", "_MEI12/a", "one.tmp", "new.tmp"):
        _f(tmp_path / f)
    now = time.time()
    fresh = {str(tmp_path / "half/2"), str(tmp_path / "new.tmp")}
    real = os.lstat

    def aged(p, **k):
        st = real(p, **k)
        t = now if str(p) in fresh else now - 10 * 86400
        return os.stat_result(st[:7] + (int(t),) * 3)
    monkeypatch.setattr(cleaner.os, "lstat", aged)
    size, n, paths = cleaner._scan_old_temp_windows(tmp_path, now - 3 * 86400)
    assert sorted(os.path.basename(p) for p in paths) == ["dead", "one.tmp"] and n == 2 and size > 0
    guard = {"root": str(tmp_path), "older_than": now - 3 * 86400, "strict": True, "folders": True}
    assert cleaner._still_old(str(tmp_path / "dead"), guard) and not cleaner._still_old(str(tmp_path / "half"), guard)


@linux
def test_system_files_are_shown_then_removed_by_the_exact_commands(tmp_path, capsys, monkeypatch):
    old, now = time.time() - 40 * 86400, time.time()
    _f(tmp_path / "var/cache/apt/archives/a.deb", when=now)
    _f(tmp_path / "var/log/journal/m/system@1.journal", when=old)
    _f(tmp_path / "var/log/journal/m/system.journal", when=old)               # the live one
    _f(tmp_path / "var/lib/systemd/coredump/core.app.1", when=old)
    _f(tmp_path / "var/lib/systemd/coredump/core.app.2", when=now)
    rows = linux_cleaner.system_junk(str(tmp_path))
    assert [r["count"] for r in rows] == [1, 1, 1]
    ran = []
    monkeypatch.setattr(linux_cleaner.os, "geteuid", lambda: 0)
    assert linux_cleaner.run_system(scan=True, call=ran.append, root=str(tmp_path)) == 0 and ran == []
    assert linux_cleaner.run_system(force_yes=True, call=lambda a: ran.append(a) or 0, root=str(tmp_path)) == 0
    assert [a[0] for a in ran] == ["apt-get", "journalctl", "find"]
    subprocess.run(ran[2], check=True)                                        # the real find, on the fake root
    assert sorted(os.listdir(tmp_path / "var/lib/systemd/coredump")) == ["core.app.2"]


def test_the_page_gets_one_checkup_at_a_time(monkeypatch):
    from macmon_core import app_webui
    runs = []
    monkeypatch.setattr(app_webui, "_CHECKUP", {"lock": app_webui.threading.Lock(), "last": None})
    monkeypatch.setattr(checkup, "report", lambda: runs.append(1) or {"parts": {}, "todo": [], "failed": []})
    t = [1000.0]
    assert app_webui.checkup_dict(clock=lambda: t[0])["at"] == 1000.0
    t[0] += 60
    app_webui.checkup_dict(clock=lambda: t[0])
    assert len(runs) == 1
    app_webui.checkup_dict("1", clock=lambda: t[0])
    t[0] += 700
    app_webui.checkup_dict(clock=lambda: t[0])
    assert len(runs) == 3


def test_unfinished_work_keeps_its_dependencies(home, monkeypatch):
    import shutil
    if not shutil.which("git"):
        pytest.skip("no git")
    old = time.time() - 60 * 86400
    tree = {"node_modules": [], "venvs": [], "pycache": [], "complete": True}
    git = ["git", "-c", "maintenance.auto=false", "-c", "gc.auto=0", "-c", "user.name=t", "-c", "user.email=t@example.com"]
    for name in ("done", "draft"):
        p = home / "Projects" / name
        for f in ("package.json", "node_modules/a/index.js", ".venv/bin/python"):
            _f(p / f)
        (p / ".gitignore").write_text("node_modules\n.venv\n")
        for c in (["init", "-q"], ["add", "."], ["commit", "-qm", "x"]):
            subprocess.run(git + c, cwd=p, check=True)
        if name == "draft":
            (p / "idea.txt").write_text("not committed")
        for d, dirs, files in os.walk(p, topdown=False):
            for n in files + dirs:
                os.utime(os.path.join(d, n), (old, old))
        os.utime(p, (old, old))
        tree["node_modules"].append(p / "node_modules")
        tree["venvs"].append(p / ".venv")
    for found in (gc._find_stale_node_modules(14, tree), gc._find_stale_venvs(14, tree)):
        assert [os.path.basename(os.path.dirname(x)) for x in found["paths"]] == ["done"], found


def test_docker_is_never_part_of_all(monkeypatch):
    """An image without a name may be the way back, and Docker has no Trash."""

    def run(cmd, **k):
        if cmd[:3] == ["docker", "system", "df"]:
            return "Build Cache\t9\t2GB\nContainers\t1\t1GB\n", "", 0
        if cmd[:2] == ["docker", "images"]:
            return "1GB\n", "", 0
        return ("id1\n", "", 0) if cmd[:2] == ["docker", "ps"] else ("", "", 0)
    monkeypatch.setattr(gc, "run_cmd", run)
    rows = gc._check_docker()
    assert len(rows) >= 2 and all(r["optional"] for r in rows)
    asked = []
    monkeypatch.setattr(gc, "confirm_action", lambda q, **k: asked.append(q))
    gc._interactive_gc([dict(r, size=1) for r in rows])
    assert asked and all("FINAL" in q for q in asked)


def test_docker_prune_asks_each_step_even_with_yes(monkeypatch):
    """Every Docker command is faked here: nothing reaches a real Docker."""
    from macmon_core import docker_mgr
    ran, asked = [], []
    monkeypatch.setattr(docker_mgr, "_docker_available", lambda: True)
    monkeypatch.setattr(docker_mgr, "run_cmd", lambda cmd, **k: (ran.append(cmd), ("", "", 0))[1])
    monkeypatch.setattr(docker_mgr, "log_action", lambda *a: None)

    def answer(q, force_yes=False, **k):
        asked.append(q)
        return force_yes or "build cache" in q
    monkeypatch.setattr(docker_mgr, "confirm_action", answer)
    docker_mgr.run_docker(prune=True, yes=True)
    assert [c for c in ran if "prune" in c] == [["docker", "builder", "prune", "-f"]]
    assert len(asked) == 4 and not any("DATA" in q for q in asked)
    docker_mgr.run_docker(prune=True, volumes=True, yes=True)
    assert "DATA" in asked[-1] and not any("volume" in c for c in ran)
