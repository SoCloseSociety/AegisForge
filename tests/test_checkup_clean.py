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
