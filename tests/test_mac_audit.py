"""Regressions from the macOS / safety-core audit. Everything runs against temp
folders and fakes: no launchctl, no Trash, no process is touched for real."""
import json
import os
import plistlib
import re
import shutil
import sqlite3
import subprocess
import time
import tomllib
import types
from pathlib import Path

import psutil
import pytest

from macmon_core import (autopilot, cleaner, disk, docker_mgr, duplicates, gc as gcmod, privacy,
                         processes, security, startup, uninstaller, utils)

DAY = 86400
REPO = Path(__file__).resolve().parent.parent
posix = pytest.mark.skipif(os.name != "posix", reason="POSIX semantics")


@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "home"
    h.mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: h))
    return h


def _write(p: Path, data=b"x", age_days=0.0) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    if age_days:
        t = time.time() - age_days * DAY
        os.utime(p, (t, t))
    return p


def _age_tree(root: Path, days: float):
    t = time.time() - days * DAY
    for r, ds, fs in os.walk(root, topdown=False):
        for n in ds + fs:
            os.utime(os.path.join(r, n), (t, t), follow_symlinks=os.utime not in os.supports_follow_symlinks)
    os.utime(root, (t, t))


def _quiet(monkeypatch, mod):
    out = []
    monkeypatch.setattr(mod, "console", types.SimpleNamespace(print=lambda *a, **k: out.append(" ".join(map(str, a)))))
    return out


# ── whole-folder removal guard ───────────────────────────────────────────

@pytest.mark.parametrize("mod", [cleaner, gcmod, uninstaller])
class TestRemovalBlocker:
    def test_a_folder_holding_a_mounted_volume_is_refused(self, mod, home, monkeypatch):
        d = home / "cache"
        _write(d / "vol/precious.txt")
        monkeypatch.setattr(psutil, "disk_partitions",
                            lambda all=False: [types.SimpleNamespace(mountpoint=os.path.realpath(d / "vol"))])
        _quiet(monkeypatch, mod)
        assert mod._trash_or_rm(d, permanent=True) is False
        assert (d / "vol/precious.txt").exists()

    def test_home_and_its_parents_are_refused(self, mod, home, monkeypatch):
        _quiet(monkeypatch, mod)
        monkeypatch.setattr(shutil, "rmtree", lambda *a, **k: pytest.fail("rmtree reached"))
        assert mod._trash_or_rm(home, permanent=True) is False
        assert mod._trash_or_rm(home.parent, permanent=True) is False

    def test_trash_that_silently_did_nothing_is_not_a_success(self, mod, home, monkeypatch):
        _quiet(monkeypatch, mod)
        monkeypatch.setattr(mod, "send2trash", lambda p: None)
        assert mod._trash_or_rm(_write(home / "f"), permanent=False) is False


@posix
def test_firmlink_prefix_does_not_hide_a_mount(home, monkeypatch):
    d = home / "d"
    d.mkdir()
    monkeypatch.setattr(psutil, "disk_partitions", lambda all=False: [
        types.SimpleNamespace(mountpoint="/System/Volumes/Data" + os.path.realpath(d) + "/mnt")])
    assert "mounted" in utils.removal_blocker(d)


# ── measuring ────────────────────────────────────────────────────────────

class _St(types.SimpleNamespace):
    pass


class TestDiskBytes:
    def test_sparse_file_counts_its_blocks(self):
        assert utils.disk_bytes(_St(st_size=10**12, st_blocks=8)) == 4096

    def test_small_file_is_not_rounded_up_and_windows_has_no_blocks(self):
        assert utils.disk_bytes(_St(st_size=7, st_blocks=8)) == 7
        assert utils.disk_bytes(_St(st_size=7)) == 7

    @posix
    def test_every_view_agrees_on_a_sparse_file(self, tmp_path):
        d = tmp_path / "base/vm"
        d.mkdir(parents=True)
        with open(d / "Docker.raw", "wb") as f:
            f.truncate(500 * 1024**2)
        if os.stat(d / "Docker.raw").st_blocks * 512 > 1024**2:
            pytest.skip("no sparse files here")
        assert utils.dir_size(d) < 1024**2
        assert disk._disk_entries(d.parent)[0]["size"] < 1024**2
        assert disk._scan_big_files(d.parent, 50 * 1024**2) == []

    @posix
    def test_hardlinks_count_once_across_top_level_entries(self, tmp_path):
        _write(tmp_path / "a/f", b"z" * 1000)
        (tmp_path / "b").mkdir()
        os.link(tmp_path / "a/f", tmp_path / "b/f")
        assert sum(e["size"] for e in disk._disk_entries(tmp_path)) == 1000

    @posix
    def test_symlinked_folder_weighs_nothing(self, tmp_path):
        _write(tmp_path / "real/f", b"z" * 1000)
        (tmp_path / "link").symlink_to(tmp_path / "real")
        assert utils.dir_size(tmp_path / "link") == 0


@pytest.mark.parametrize("ts", [1e18, -1e18, float("inf")])
def test_absurd_dates_do_not_abort_a_report(ts):
    assert utils.format_date(ts) == "?"


def test_run_cmd_survives_non_utf8_output_and_a_non_executable(tmp_path):
    import sys
    out, _, rc = utils.run_cmd([sys.executable, "-c", "import os; os.write(1, b'a\\xff\\xfeb')"])
    assert rc == 0 and out.startswith("a") and out.endswith("b")
    if os.name == "posix":
        assert utils.run_cmd([str(_write(tmp_path / "noexec"))])[2] == -2


# ── cleaner ──────────────────────────────────────────────────────────────

class TestCleanerAge:
    def test_fresh_file_with_an_old_mtime_is_not_old(self, tmp_path):
        """`tar -x` into /tmp a second ago: mtime 2019, ctime now."""
        _write(tmp_path / "extracted.bin", age_days=2000)
        assert cleaner._scan_old_files(tmp_path, time.time() - 3 * DAY, strict=True)[1] == 0

    def test_future_mtime_never_counts_as_old(self):
        old = time.time() - 900 * DAY
        assert cleaner._last_change(_St(st_mtime=time.time() + 900 * DAY, st_ctime=old)) > time.time()

    def test_other_volume_mounted_in_temp_is_not_entered(self, tmp_path, monkeypatch):
        _write(tmp_path / "mnt/data.doc", age_days=100)
        _write(tmp_path / "old.tmp", age_days=100)
        real = os.lstat

        def lstat(p, **k):
            st = real(p, **k)
            return _St(st_dev=-1, st_mode=st.st_mode) if str(p).endswith("mnt") else st
        monkeypatch.setattr(cleaner.os, "lstat", lstat)
        monkeypatch.setattr(cleaner, "IS_WINDOWS", False)       # there, a file created today is never old
        _, _, paths = cleaner._scan_old_files(tmp_path, time.time() - 3 * DAY)
        assert [Path(p).name for p in paths] == ["old.tmp"]


class TestCleanerPreviewToAction:
    @pytest.fixture
    def root(self, tmp_path, monkeypatch):
        monkeypatch.setattr(cleaner, "_trash_or_rm", lambda p, permanent=False: (p.unlink(), True)[1])
        r = tmp_path / "logs"
        r.mkdir()
        return r

    def _guard(self, root):
        return {"root": str(root), "older_than": time.time() - 7 * DAY}

    def test_file_written_again_since_the_preview_is_kept(self, root):
        f, g = _write(root / "a.log", age_days=30), self._guard(root)
        f.write_text("new line")
        assert cleaner._clean_paths([str(f)], guard=g) == 0 and f.exists()

    def test_old_file_is_removed(self, root):
        f = _write(root / "a.log", b"12345", age_days=30)
        assert cleaner._clean_paths([str(f)], guard=self._guard(root)) == 5 and not f.exists()

    @posix
    def test_parent_swapped_for_a_symlink_is_not_followed(self, root, tmp_path):
        f = _write(root / "sub/a.log", age_days=30)
        doc = _write(tmp_path / "Documents/a.log", age_days=30)
        shutil.rmtree(root / "sub")
        (root / "sub").symlink_to(doc.parent)
        assert cleaner._clean_paths([str(f)], guard=self._guard(root)) == 0 and doc.exists()

    def test_the_scan_hands_the_guard_over(self, home, monkeypatch):
        logs = home / "Logs"
        _write(logs / "a.log", age_days=30)
        monkeypatch.setattr(cleaner, "log_dirs", lambda: [logs])
        monkeypatch.setattr(cleaner, "temp_dirs", lambda: [home])
        monkeypatch.setattr(cleaner, "load_config", lambda: {})
        res = cleaner._scan_system_junk()
        guarded = [r for r in res if "guard" in r]              # a real Mac adds its own crash reports
        assert len(guarded) >= 1 and all(r["guard"]["root"] and r["guard"]["older_than"] < time.time() for r in guarded)
        assert guarded[-1]["guard"]["strict"] is True


class TestCleanerCategories:
    def test_live_data_is_not_a_default_cache(self):
        for key in ("zoom_cache", "vscode_obsolete", "cursor_obsolete"):
            assert cleaner.APP_CLEANERS[key].get("risky"), key
        assert not any("WebKit" in str(p) for p in cleaner.SAFARI_EXTRA["cache"])

    def test_group_module_never_takes_the_irreplaceable_archives(self, monkeypatch):
        _quiet(monkeypatch, cleaner)
        seen, real = [], cleaner._clean_module
        monkeypatch.setattr(cleaner, "_clean_module", lambda k, *a: seen.append(k))
        real("xcode", force_yes=True)
        real("vscode", force_yes=True)
        assert seen and not any(cleaner.APP_CLEANERS[k].get("risky") for k in seen)

    def test_crash_reports_are_counted_once(self, home, monkeypatch):
        logs = home / "Library/Logs"
        _write(logs / "DiagnosticReports/x.ips", b"1234", age_days=30)
        monkeypatch.setattr(cleaner, "log_dirs", lambda: [logs])
        monkeypatch.setattr(cleaner, "temp_dirs", lambda: [])
        monkeypatch.setattr(cleaner, "load_config", lambda: {})
        res = [r for r in cleaner._scan_system_junk() if str(home) in "".join(r["paths"])]
        assert sum(r["size"] for r in res) == 4

    def test_user_caches_leave_out_what_other_categories_list(self, home, monkeypatch):
        c = home / "Library/Caches"
        _write(c / "Google/Chrome/f", b"x" * 100)
        _write(c / "Google/Other/f", b"x" * 10)
        _write(c / "JetBrains/f", b"x" * 50)
        monkeypatch.setattr(cleaner, "cache_dirs", lambda: [c])
        r = cleaner._scan_user_caches({str(c / "Google/Chrome"), str(c / "JetBrains")})
        assert r[0]["size"] == 10 and r[0]["paths"] == [str(c / "Google")]

    @pytest.mark.parametrize("ext", ["sfl2", "sfl3", "sfl4"])
    def test_recent_items_of_every_format(self, home, monkeypatch, ext):
        f = _write(home / f"com.apple.LSSharedFileList.RecentDocuments.{ext}")
        _write(home / "com.apple.LSSharedFileList.FavoriteItems.sfl4")
        monkeypatch.setattr(privacy, "_SFL_DIR", home)
        assert privacy._recent_sfl_files() == [f]

    def test_interactive_clean_counts_as_a_clean(self, monkeypatch):
        rows = []
        _quiet(monkeypatch, cleaner)
        monkeypatch.setattr(cleaner, "confirm_action", lambda *a, **k: True)
        monkeypatch.setattr(cleaner, "_clean_paths", lambda *a, **k: 9)
        monkeypatch.setattr(cleaner, "get_db", lambda: types.SimpleNamespace(
            execute=lambda q, a: rows.append(a), commit=lambda: None, close=lambda: None))
        cleaner._interactive_clean([{"name": "n", "size": 10, "paths": []}])
        assert rows == [("clean", 10, 9)]

    def test_legacy_launchctl_load_failure_with_exit_0_is_reported(self, home, monkeypatch):
        out = _quiet(monkeypatch, cleaner)
        monkeypatch.setattr(cleaner, "IS_MAC", True)
        monkeypatch.setattr(cleaner, "run_cmd", lambda *a, **k: ("", "Load failed: 5: Input/output error", 0))
        cleaner._setup_schedule()
        assert "failed" in out[-1]


# ── gc ───────────────────────────────────────────────────────────────────

class TestGcStale:
    @pytest.fixture
    def project(self, home, monkeypatch):
        # a bare imitation of a repository: what git says of a real one is tested in test_checkup_clean
        monkeypatch.setattr(gcmod, "_unfinished", lambda p, known: False)
        p = home / "code/app"
        _write(p / "package.json")
        _write(p / "src/index.js")
        _write(p / "node_modules/x/i.js", b"x" * 100)
        _write(p / ".git/HEAD")
        _write(p / ".git/logs/HEAD")
        _age_tree(home / "code", 60)
        return p

    def _found(self):
        return gcmod._find_stale_node_modules(14)

    def test_untouched_project_is_stale(self, project):
        assert self._found()["paths"] == [str(project / "node_modules")]

    @pytest.mark.parametrize("touched", ["src/index.js", ".git/logs/HEAD"])
    def test_edited_or_committed_project_is_active(self, project, touched):
        os.utime(project / touched)
        assert self._found()["count"] == 0

    def test_future_date_is_active(self, project):
        t = time.time() + 400 * DAY
        os.utime(project / "src/index.js", (t, t))
        assert self._found()["count"] == 0

    def test_too_big_to_judge_is_active(self, project):
        assert gcmod._project_active(project, time.time() - DAY, limit=1) is True

    @posix
    def test_symlinked_node_modules_is_ignored(self, project, home):
        shutil.move(project / "node_modules", home / "shared")
        (project / "node_modules").symlink_to(home / "shared")
        _age_tree(home / "code", 60)
        assert self._found()["count"] == 0

    @posix
    def test_same_folder_under_two_names_is_listed_once(self, project, home):
        (home / "dev").symlink_to(home / "code")
        assert self._found()["count"] == 1

    def test_work_resumed_during_the_prompt_is_spared(self, project, monkeypatch):
        _quiet(monkeypatch, gcmod)
        r = self._found()
        os.utime(project / "src/index.js")
        assert gcmod._delete_paths(r["paths"], True, r["stale_cutoff"]) == 0
        assert (project / "node_modules").exists()

    def test_pycache_inside_a_venv_is_not_counted(self, home):
        _write(home / "code/p/.venv/pyvenv.cfg")
        _write(home / "code/p/.venv/lib/__pycache__/a.pyc", b"12")
        _write(home / "code/p/__pycache__/a.pyc", b"123")
        assert gcmod._find_pycache(-1)["size"] == 3


def test_docker_preview_lists_every_container_the_prune_removes(monkeypatch):
    calls = []

    def run(cmd, **k):
        calls.append(cmd)
        return "", "", 0
    monkeypatch.setattr(gcmod, "run_cmd", run)
    gcmod._check_docker()
    ps = next(c for c in calls if c[:2] == ["docker", "ps"])
    assert {"status=exited", "status=created", "status=dead"} <= set(ps)


@pytest.mark.parametrize("fn", [gcmod._check_homebrew, gcmod._check_go_cache])
def test_empty_tool_answer_is_not_the_current_folder(fn, tmp_path, monkeypatch):
    _write(tmp_path / "pkg/mod/cache/f")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(gcmod, "run_cmd", lambda *a, **k: ("\n", "", 0))
    assert fn() is None


# ── duplicates ───────────────────────────────────────────────────────────

class TestDuplicates:
    def _run(self, monkeypatch, base, **kw):
        monkeypatch.setattr(duplicates, "log_action", lambda *a: None)
        duplicates.run_dupes([str(base)], auto_keep_newest=True, permanent=True, force_yes=True, **kw)

    @pytest.mark.parametrize("pkg", ["Photos Library.photoslibrary", "Foo.app", "Disk.sparsebundle"])
    def test_package_content_is_never_a_duplicate(self, tmp_path, monkeypatch, pkg):
        inside = _write(tmp_path / pkg / "originals/a.jpg", b"img" * 100, age_days=9)
        _write(tmp_path / "Downloads/a.jpg", b"img" * 100)
        self._run(monkeypatch, tmp_path)
        assert inside.exists()

    def test_evicted_icloud_file_is_never_read(self, tmp_path, monkeypatch):
        f = _write(tmp_path / "a", b"same")
        _write(tmp_path / "b", b"same")
        real = Path.stat

        def stat(self, **k):
            st = real(self, **k)
            if self != f:
                return st
            return _St(st_flags=0x40000000, **{n: getattr(st, n) for n in dir(st) if n.startswith("st_") and n != "st_flags"})
        monkeypatch.setattr(Path, "stat", stat)
        monkeypatch.setattr(duplicates, "fast_hash", lambda d: pytest.fail("a file was read"))
        self._run(monkeypatch, tmp_path)

    @pytest.mark.parametrize("which", ["kept", "duplicate"])
    def test_change_during_the_prompt_stops_the_deletion(self, tmp_path, monkeypatch, which):
        old, new = _write(tmp_path / "old", b"same", age_days=9), _write(tmp_path / "new", b"same")

        def confirm(*a, **k):
            new.unlink() if which == "kept" else old.write_bytes(b"edited since")
            return True
        monkeypatch.setattr(duplicates, "confirm_action", confirm)
        self._run(monkeypatch, tmp_path)
        assert old.exists()

    def test_absurd_mtime_does_not_abort(self, tmp_path, monkeypatch):
        a = _write(tmp_path / "a", b"same")
        _write(tmp_path / "b", b"same")
        try:
            os.utime(a, (10**12, 10**12))
        except OSError:
            pytest.skip("filesystem refuses the date")
        self._run(monkeypatch, tmp_path)
        assert len(list(tmp_path.iterdir())) == 1

    @posix
    def test_lock_links_are_not_broken_links(self, tmp_path, monkeypatch):
        monkeypatch.setattr(duplicates, "log_action", lambda *a: None)
        for n in ("SingletonLock", "lock", ".#notes.txt"):
            (tmp_path / n).symlink_to("host-1234")
        (tmp_path / "dead").symlink_to(tmp_path / "nope")
        duplicates._find_broken_symlinks([str(tmp_path)], False, True)
        assert sorted(p.name for p in tmp_path.iterdir()) == [".#notes.txt", "SingletonLock", "lock"]

    @posix
    def test_link_replaced_by_a_file_during_the_prompt_is_kept(self, tmp_path, monkeypatch):
        link = tmp_path / "x"
        link.symlink_to(tmp_path / "nope")

        def confirm(*a, **k):
            link.unlink()
            link.write_text("real data")
            return True
        monkeypatch.setattr(duplicates, "confirm_action", confirm)
        monkeypatch.setattr(duplicates, "log_action", lambda *a: None)
        duplicates._find_broken_symlinks([str(tmp_path)], False, False)
        assert link.read_text() == "real data"


# ── uninstaller ──────────────────────────────────────────────────────────

def _bundle(apps: Path, name: str, bid: str):
    p = apps / f"{name}.app/Contents/Info.plist"
    p.parent.mkdir(parents=True)
    p.write_bytes(plistlib.dumps({"CFBundleIdentifier": bid, "CFBundleExecutable": "Electron"}))


class TestUninstaller:
    @pytest.fixture(autouse=True)
    def _defaults(self, monkeypatch):
        def run(cmd, **k):
            data = plistlib.loads(Path(cmd[2]).read_bytes())
            return data[cmd[3]] + "\n", "", 0
        monkeypatch.setattr(uninstaller, "run_cmd", run)

    def test_leftovers_of_another_installed_app_are_kept(self, home):
        apps = home / "Applications"
        _bundle(apps, "Google Chrome", "com.google.Chrome")
        _bundle(apps, "Google Chrome Canary", "com.google.Chrome.canary")
        lib = home / "Library"
        for d in ("Caches/com.google.Chrome", "Caches/com.google.Chrome.helper", "Caches/com.google.Chrome.canary",
                  "Application Support/Google Chrome Canary"):
            (lib / d).mkdir(parents=True)
        names = {i["path"].name for i in uninstaller._find_leftovers("Google Chrome")}
        assert names == {"Google Chrome.app", "com.google.Chrome", "com.google.Chrome.helper"}

    def test_a_vendor_is_not_an_app(self):
        assert uninstaller._matches_app("com.apple.finder.plist", ["com.apple"]) is False
        assert uninstaller._matches_app("com.spotify.client.plist", ["com.spotify.client"]) is True
        assert uninstaller._matches_app("zoom.us.plist", ["zoom.us"]) is True

    def test_only_processes_of_the_bundle_are_killed(self, home, monkeypatch):
        _bundle(home / "Applications", "Visual Studio Code", "com.microsoft.VSCode")
        root = os.path.realpath(home / "Applications/Visual Studio Code.app")
        killed = []

        class P:
            def __init__(self, pid, name, exe):
                self.info, self._exe = {"pid": pid, "name": name}, exe

            def exe(self):
                return self._exe

            def terminate(self):
                killed.append(self.info["pid"])

            kill = terminate
        monkeypatch.setattr(psutil, "process_iter", lambda *a, **k: [
            P(900001, "Electron", os.path.join(root, "Contents/MacOS/Electron")),
            P(900002, "Electron", "/work/other/node_modules/electron/dist/Electron"),
            P(900003, "Code Helper", os.path.join(root, "Contents/Frameworks/Code Helper"))])
        monkeypatch.setattr(uninstaller.time, "sleep", lambda s: None)
        _quiet(monkeypatch, uninstaller)
        uninstaller._kill_app_processes("Visual Studio Code")
        assert set(killed) == {900001, 900003}


# ── startup ──────────────────────────────────────────────────────────────

class TestStartup:
    @pytest.fixture
    def agents(self, home, monkeypatch):
        d = home / "Library/LaunchAgents"
        d.mkdir(parents=True)
        monkeypatch.setattr(startup, "AGENT_DIRS", {"User LaunchAgents": d})
        monkeypatch.setattr(startup, "MACMON_DIR", home / ".macmon")
        monkeypatch.setattr(startup, "_get_uid", lambda: 501)
        monkeypatch.setattr(startup, "log_action", lambda *a: None)
        monkeypatch.setattr(startup, "run_cmd", lambda *a, **k: ("", "", 0))
        monkeypatch.setattr(startup, "send2trash", None)
        return d

    def _plist(self, d, name, data):
        (d / name).write_bytes(plistlib.dumps(data))
        return d / name

    def test_malformed_plists_do_not_abort_the_list(self, agents):
        self._plist(agents, "list.plist", ["not", "a", "job"])
        self._plist(agents, "int.plist", {"Label": 42, "ProgramArguments": [7]})
        self._plist(agents, "empty.plist", {"Label": "e", "ProgramArguments": []})
        assert sorted(i["label"] for i in startup._get_all_items()) == ["42", "e", "list"]

    def test_status_tells_running_loaded_and_disabled_apart(self, agents, monkeypatch):
        for n in ("run", "idle", "off"):
            self._plist(agents, f"{n}.plist", {"Label": n})

        def run(cmd, **k):
            if cmd == ["launchctl", "list"]:
                return "PID\tStatus\tLabel\n12\t0\trun\n-\t0\tidle\n", "", 0
            if cmd == ["launchctl", "print-disabled", "gui/501"]:
                return '\tdisabled services = {\n\t\t"off" => disabled\n\t\t"idle" => enabled\n\t}\n', "", 0
            return "", "", 1
        monkeypatch.setattr(startup, "run_cmd", run)
        got = {i["label"]: (i["is_loaded"], i["is_running"], i["disabled"]) for i in startup._get_all_items()}
        assert got == {"run": (True, True, False), "idle": (True, False, False), "off": (False, False, True)}

    def test_print_disabled_before_macos_13(self, monkeypatch):
        monkeypatch.setattr(startup, "run_cmd", lambda *a, **k: ('"a" => true\n"b" => false\n', "", 0))
        assert startup._get_disabled_labels("system") == {"a"}

    def test_label_wins_over_a_file_name(self, agents):
        self._plist(agents, "a.plist", {"Label": "other"})
        want = self._plist(agents, "z.plist", {"Label": "a"})
        assert startup._find_plist("a") == str(want)
        assert startup._find_plist("a.plist") == str(agents / "a.plist")

    def test_delete_keeps_a_copy_when_there_is_no_trash(self, agents, home):
        p = self._plist(agents, "a.plist", {"Label": "a"})
        startup._delete_item("a", force_yes=True)
        assert not p.exists()
        assert len(list((home / ".macmon/removed-startup").iterdir())) == 1

    def test_no_permission_means_nothing_is_unloaded(self, agents, monkeypatch):
        p = self._plist(agents, "a.plist", {"Label": "a"})
        monkeypatch.setattr(startup.os, "access", lambda *a: False)
        monkeypatch.setattr(startup, "run_cmd", lambda *a, **k: pytest.fail("unloaded anyway"))
        startup._delete_item("a", force_yes=True)
        assert p.exists()

    @posix
    def test_sudo_still_means_the_users_own_domain(self, monkeypatch):
        monkeypatch.setattr(os, "getuid", lambda: 0)
        monkeypatch.setenv("SUDO_UID", "501")
        assert startup._get_uid() == 501
        monkeypatch.delenv("SUDO_UID")
        assert startup._get_uid() == 0


# ── security ─────────────────────────────────────────────────────────────

class TestSecurityParsing:
    @pytest.mark.parametrize("fn,out,rc,status", [
        ("_check_sip", "System Integrity Protection status: enabled.\n", 0, "pass"),
        ("_check_sip", "System Integrity Protection status: disabled.\n", 0, "fail"),
        ("_check_sip", "System Integrity Protection status: unknown (Custom Configuration).\n\nConfiguration:\n"
                       "\tKext Signing: enabled\n\tFilesystem Protections: disabled\n", 0, "warn"),
        ("_check_gatekeeper", "assessments enabled\n", 0, "pass"),
        ("_check_gatekeeper", "assessments disabled\n", 1, "fail"),
        ("_check_gatekeeper", "", 1, "warn"),
        ("_check_filevault", "FileVault is On.\n", 0, "pass"),
        ("_check_filevault", "FileVault is Off.\n", 0, "fail"),
        ("_check_filevault", "Encryption in progress: Percent completed = 12\n", 0, "warn"),
        ("_check_filevault", "something new\n", 0, "warn"),
    ])
    def test_status(self, monkeypatch, fn, out, rc, status):
        monkeypatch.setattr(security, "run_cmd", lambda *a, **k: (out, "", rc))
        assert getattr(security, fn)()["status"] == status

    def test_failed_connection_probe_is_not_a_pass(self, monkeypatch):
        monkeypatch.setattr(security, "run_cmd", lambda *a, **k: ("", "Command timed out", -1))
        assert security._find_suspicious_connections() is None
        ok = {"name": "x", "status": "pass", "detail": ""}
        monkeypatch.setattr(security, "_run_checks", lambda say: [ok, ok, ok, ok, None, [], [], [], ok, ok])
        row = next(f for f in security._security_checks()[1] if f["name"] == "Suspicious Connections")
        assert row["status"] == "warn"

    def test_partial_lsof_listing_is_still_read(self, monkeypatch):
        line = "evil 42 me 3u IPv4 0x1 0t0 TCP 10.0.0.2:5000->10.0.0.9:4444 (ESTABLISHED)"
        monkeypatch.setattr(security, "run_cmd", lambda *a, **k: ("HEADER\n" + line, "", 1))
        assert len(security._find_suspicious_connections()) == 1

    def test_nameless_process_does_not_abort_the_scan(self, monkeypatch):
        p = types.SimpleNamespace(info={"pid": 9, "name": None, "exe": None, "cmdline": None, "memory_info": None})
        monkeypatch.setattr(psutil, "process_iter", lambda *a, **k: [p])
        assert security._find_remote_tools() == [] and security._find_suspicious_processes() == []
        assert utils.categorize_process(None) == "other"

    @pytest.mark.parametrize("ip", ["0.0.0.0/0", "::/0", "127.0.0.1", "::1", "0.0.0.0"])
    def test_block_ip_refuses_to_cut_the_machine_off(self, home, monkeypatch, ip):
        _quiet(monkeypatch, security)
        monkeypatch.setattr(security, "run_cmd", lambda *a, **k: pytest.fail("pfctl called"))
        security._block_ip(ip)
        assert not (home / ".macmon/blocked_ips.conf").exists()

    def test_unblock_says_when_pf_was_not_updated(self, home, monkeypatch):
        out = _quiet(monkeypatch, security)
        _write(home / ".macmon/blocked_ips.conf", b"block drop from 1.2.3.4 to any\n")
        monkeypatch.setattr(security, "run_cmd", lambda *a, **k: ("", "a password is required", 1))
        security._unblock_ip("1.2.3.4")
        assert "still blocks" in " ".join(out) and "Unblocked" not in " ".join(out)


# ── processes ────────────────────────────────────────────────────────────

class TestPortsAndLocks:
    def _conn(self, pid, status):
        return types.SimpleNamespace(laddr=types.SimpleNamespace(port=3000), pid=pid, status=status)

    def test_only_listeners_hold_a_port(self, monkeypatch):
        monkeypatch.setattr(psutil, "net_connections", lambda kind="inet": [
            self._conn(900001, psutil.CONN_LISTEN), self._conn(900002, psutil.CONN_ESTABLISHED)])
        assert processes._port_holders([3000]) == {3000: [900001]}

    @pytest.mark.parametrize("name,exe", [("ControlCenter", "/System/Library/CoreServices/ControlCenter.app/x"), ("Finder", "")])
    def test_system_holder_is_left_alone(self, monkeypatch, name, exe):
        out = _quiet(monkeypatch, processes)
        monkeypatch.setattr(processes, "_port_holders", lambda ports: {5000: [900001]})
        monkeypatch.setattr(psutil, "Process", lambda pid: types.SimpleNamespace(
            name=lambda: name, exe=lambda: exe, terminate=lambda: pytest.fail("killed")))
        processes._free_port(5000, force_yes=True)
        assert "left alone" in out[0]

    @pytest.mark.parametrize("exc", [psutil.AccessDenied(1), psutil.NoSuchProcess(1)])
    def test_unreadable_process_is_not_dead(self, monkeypatch, exc):
        def boom(pid):
            raise exc
        monkeypatch.setattr(psutil, "Process", boom)
        monkeypatch.setattr(psutil, "net_connections", lambda kind="inet": [self._conn(900001, psutil.CONN_LISTEN)])
        monkeypatch.setattr(processes, "run_cmd", lambda *a, **k: ("900001\n", "", 0))
        assert processes._find_dead_port_holders([3000]) == []
        assert processes._find_dead_port_holders_lsof([3000]) == []

    def test_recycled_orphan_pid_is_not_killed(self, monkeypatch):
        _quiet(monkeypatch, processes)
        o = {"pid": 900001, "name": "node", "cpu_percent": 0, "ram": 0, "category": "node", "create_time": 1000.0}
        monkeypatch.setattr(processes, "_orphan_candidates", lambda: ([o], 0))
        monkeypatch.setattr(processes, "log_action", lambda *a: None)
        monkeypatch.setattr(psutil, "Process", lambda pid: types.SimpleNamespace(
            create_time=lambda: 2000.0, terminate=lambda: pytest.fail("killed")))
        assert processes._kill_orphans(force_yes=True) == 0

    @pytest.mark.skipif(processes.fcntl is None, reason="flock")
    def test_a_lockfile_with_content_is_a_document(self, tmp_path):
        assert processes._lock_is_stale(_write(tmp_path / "yarn.lock", b"# yarn lockfile v1\n")) is False
        assert processes._lock_is_stale(_write(tmp_path / "app.lock", b"")) is True


# ── docker, autopilot, privacy ───────────────────────────────────────────

def test_volume_in_use_is_an_exact_name(monkeypatch):
    def run(cmd, **k):
        if cmd[:2] == ["docker", "ps"]:
            assert "--no-trunc" in cmd
            return "mydb,cache\n", "", 0
        return "db\tlocal\t/x\ncache\tlocal\t/y\n", "", 0
    monkeypatch.setattr(docker_mgr, "run_cmd", run)
    assert {r["name"]: r["in_use"] for r in docker_mgr._volumes_data()} == {"db": False, "cache": True}


class TestAutopilot:
    def test_recycled_pid_is_not_the_daemon(self, tmp_path, monkeypatch):
        f = _write(tmp_path / "daemon.pid", str(os.getpid()).encode())
        monkeypatch.setattr(autopilot, "DAEMON_PID_FILE", f)
        monkeypatch.setattr(autopilot, "_is_macmon_process", lambda pid: True)
        assert autopilot._read_daemon_pid() == os.getpid()
        old = psutil.Process().create_time() - 3600      # file written before we started
        os.utime(f, (old, old))
        assert autopilot._read_daemon_pid() is None

    @pytest.mark.skipif(not hasattr(time, "tzset"), reason="tzset")
    def test_last_clean_is_read_as_utc(self, monkeypatch):
        monkeypatch.setenv("TZ", "Asia/Singapore")
        time.tzset()
        try:
            db = sqlite3.connect(":memory:")
            db.row_factory = sqlite3.Row
            db.execute("CREATE TABLE scan_history (id INTEGER PRIMARY KEY, scan_type TEXT, timestamp TEXT DEFAULT (datetime('now')))")
            db.execute("INSERT INTO scan_history (scan_type) VALUES ('clean')")
            assert abs(autopilot._get_hours_since(db, "clean")) < 0.1
        finally:
            monkeypatch.undo()
            time.tzset()

    def test_app_that_did_not_reopen_stays_in_the_session(self, tmp_path, monkeypatch):
        f = _write(tmp_path / "s.json", json.dumps({"killed_apps": ["mail", "slack"]}).encode())
        _quiet(monkeypatch, autopilot)
        monkeypatch.setattr(autopilot, "require_os", lambda *a: None)
        monkeypatch.setattr(autopilot, "FOCUS_SESSION_FILE", f)
        monkeypatch.setattr(autopilot, "load_config", lambda: {})
        monkeypatch.setattr(autopilot, "log_action", lambda *a: None)
        monkeypatch.setattr(autopilot, "run_cmd", lambda cmd, **k: ("", "", int(cmd[-1] == "slack")))
        autopilot.restore_focus()
        assert json.loads(f.read_text())["killed_apps"] == ["slack"]
        f.write_text("{broken")
        autopilot.restore_focus()      # says so, does not raise


def test_history_trim_keeps_the_bytes(tmp_path):
    f = _write(tmp_path / "h", b"one\ntwo \xe2\x80\xa8 still two \x1c\x85\nthree\n")
    assert privacy._execute_wipe("clear_file", {"path": str(f)}, keep_lines=2)
    assert f.read_bytes() == b"two \xe2\x80\xa8 still two \x1c\x85\nthree\n"


# ── packaging ────────────────────────────────────────────────────────────

class TestPackaging:
    def test_requirements_and_version_agree(self):
        proj = tomllib.loads((REPO / "pyproject.toml").read_text())["project"]
        reqs = (REPO / "requirements.txt").read_text().split()
        assert sorted(reqs) == sorted(proj["dependencies"])
        assert f'__version__ = "{proj["version"]}"' in (REPO / "macmon.py").read_text()

    def test_readme_counts(self):
        readme = (REPO / "README.md").read_text(encoding="utf-8")
        commands = (REPO / "macmon.py").read_text(encoding="utf-8").count("@app.command(")
        modules = len([p for p in (REPO / "macmon_core").glob("*.py") if p.name != "__init__.py"])
        assert set(re.findall(r"(\d+) commands", readme)) == {str(commands)}
        assert set(re.findall(r"(\d+) modules", readme)) == {str(modules)}

    @posix
    @pytest.mark.skipif(not shutil.which("bash"), reason="bash")
    def test_failed_install_restores_the_previous_one(self, tmp_path):
        src, h, bin_ = tmp_path / "src", tmp_path / "h", tmp_path / "bin"
        _write(src / "macmon.py")
        _write(src / "requirements.txt")
        _write(src / "macmon_core/__init__.py")
        shutil.copy(REPO / "install.sh", src)
        _write(h / ".macmon/app/macmon.py", b"previous")
        _write(h / ".macmon/venv/bin/python", b"previous")
        py = _write(bin_ / "python3", b'#!/bin/bash\n[ "$1" = "-c" ] && { echo 3.12; exit 0; }\nexit 1\n')
        py.chmod(0o755)
        r = subprocess.run(["bash", str(src / "install.sh")], capture_output=True, timeout=30,
                           env={"HOME": str(h), "PATH": f"{bin_}:/usr/bin:/bin"})
        assert r.returncode != 0
        assert (h / ".macmon/app/macmon.py").read_bytes() == b"previous"
        assert (h / ".macmon/venv/bin/python").read_bytes() == b"previous"
