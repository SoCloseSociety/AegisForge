"""Who holds the memory, what the projects leave behind, how long programs wait."""
import os
import time

import pytest

from macmon_core import gc as gcmod
from macmon_core import linux_vitals, memory


def proc(pid, name, ppid=1, cmd="", held=200e6, age=7200, cores=0.0, session="", keep=False):
    cmd = cmd or name
    return {"pid": pid, "name": name, "ppid": ppid, "cmd": cmd, "argv": cmd.split(), "held": int(held), "exact": True,
            "age": age, "cores": cores, "session": session, "keep": keep}


def table(*rows):
    return {r["pid"]: r for r in rows}


@pytest.fixture(autouse=True)
def no_real_session_files(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))


def test_a_process_counts_for_the_application_above_it():
    r = memory.analyse(table(
        proc(10, "code"), proc(11, "code", 10, "code --type=renderer --vscode-window-config=x"),
        proc(12, "node", 11, "node server.js"), proc(20, "claude", 11), proc(21, "bash", 20)))
    apps = {a["name"]: a for a in r["apps"]}
    assert apps["VS Code"]["count"] == 3 and apps["VS Code"]["windows"] == 1
    assert apps["AI sessions"]["count"] == 2 and apps["AI sessions"]["agents"] == 1


def test_only_what_an_ended_session_left_is_called_left_behind():
    r = memory.analyse(table(
        proc(20, "claude"), proc(21, "python", 20, "python work.py", session="alive"),
        proc(30, "python", 1, "python alive.py", session="alive"),
        proc(31, "python", 1, "python old.py", session="ended"),
        proc(32, "python", 1, "python kept.py", session="ended", keep=True),
        proc(33, "code", 1, session="ended")))
    assert [x["pid"] for x in r["left_behind"]] == [31]


def test_an_agent_that_cannot_be_named_stops_the_guessing():
    r = memory.analyse(table(proc(20, "claude"), proc(31, "python", 1, session="ended")))
    assert r["left_behind"] == []


def test_idle_needs_age_silence_and_size():
    e = dict(cmd="qemu-system-x86_64 -avd x")
    r = memory.analyse(table(
        proc(1, "qemu-system-x86_64", 0, **e), proc(2, "qemu-system-x86_64", 0, age=60, **e),
        proc(3, "qemu-system-x86_64", 0, cores=0.5, **e), proc(4, "qemu-system-x86_64", 0, held=1e6, **e),
        proc(5, "qemu-system-x86_64", 0, keep=True, **e), proc(6, "postgres", 0)))
    assert [x["pid"] for x in r["idle"]] == [1]


def test_a_mac_is_never_asked_for_the_exact_figure(monkeypatch):
    class P:
        def memory_info(self):
            return type("M", (), {"rss": 7})()

        def memory_full_info(self):
            raise AssertionError("hangs on macOS")
    monkeypatch.setattr(memory, "IS_MAC", True)
    assert memory._held(P()) == (7, False)


def test_the_real_machine_is_read():
    r = memory.report(0.1)
    assert r["apps"] and sum(a["count"] for a in r["apps"]) > 1
    assert r["apps"] == sorted(r["apps"], key=lambda a: -a["held"])


def _f(p, text="x"):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


def test_projects_are_found_wherever_they_are(tmp_path):
    home, disk = tmp_path / "home/me", tmp_path / "disk"
    _f(home / "Projets/a/.git/HEAD")
    _f(home / "Music/song.mp3")
    _f(home / ".hidden/b/.git/HEAD")
    _f(disk / "work-x/family/c/.git/HEAD")
    got = {os.path.relpath(b, tmp_path).replace(os.sep, "/")
           for b in gcmod._project_bases([str(home / ".hidden")], home, [str(disk)])}
    assert got == {"home/me/Projets", "home/me/.hidden", "disk/work-x"}


def test_one_walk_finds_the_three_and_enters_none(tmp_path):
    p = tmp_path / "p"
    _f(p / "package.json")
    _f(p / "node_modules/x/node_modules/y/i.js")
    _f(p / "node_modules/x/package.json")
    _f(p / ".venv/pyvenv.cfg")
    _f(p / ".venv/lib/__pycache__/m.pyc")
    _f(p / "custom-env/pyvenv.cfg")
    _f(p / "custom-env/lib/__pycache__/m.pyc")
    _f(p / "src/__pycache__/m.pyc")
    _f(p / ".env/settings")                     # a plain folder, not a virtual environment
    r = gcmod._walk_projects([tmp_path])
    rel = {k: [os.path.relpath(x, p).replace(os.sep, "/") for x in r[k]] for k in ("node_modules", "venvs", "pycache")}
    assert rel == {"node_modules": ["node_modules"], "venvs": [".venv"], "pycache": ["src/__pycache__"]}
    assert r["complete"] is True
    assert gcmod._walk_projects([tmp_path], -1)["complete"] is False


def test_the_big_stores_are_shown_and_never_offered_for_removal(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(gcmod, "_STORE_MIN", 1)
    _f(tmp_path / ".cache/huggingface/hub/model.bin", "x" * 5000)
    stores = gcmod._find_stores(tmp_path)
    assert [(c["name"], c["action"]) for c in stores] == [("Hugging Face models", "info")]
    handed = []
    monkeypatch.setattr(gcmod, "_execute_gc", lambda cats, *a: handed.extend(cats))
    monkeypatch.setattr(gcmod, "_find_stores", lambda: stores)
    monkeypatch.setattr(gcmod, "_check_docker", list)
    monkeypatch.setattr(gcmod, "_project_bases", lambda *a: [])
    npm = {"name": "npm cache", "size": 5000, "count": 1, "paths": [str(tmp_path / ".npm")], "action": "delete"}
    monkeypatch.setattr(gcmod, "package_caches", lambda: [npm])
    gcmod.run_gc(all_gc=True, force_yes=True)
    assert handed and all(c["action"] != "info" for c in handed)
    assert (tmp_path / ".cache/huggingface/hub/model.bin").exists()


def _psi(root, cpu, io_some, io_full):
    for res, some, full in (("cpu", cpu, 0), ("io", io_some, io_full)):
        _f(root / "proc/pressure" / res, f"some avg10=0 avg60={some} avg300=0 total=1\n"
                                         f"full avg10=0 avg60={full} avg300=0 total=1\n")


@pytest.mark.parametrize("cpu, io_some, io_full, want", [
    (5, 3, 1, ["pass", "pass"]), (60, 45, 5, ["warn", "warn"]), (90, 80, 50, ["fail", "fail"])])
def test_waiting_is_what_counts_not_the_queue(tmp_path, cpu, io_some, io_full, want):
    _psi(tmp_path, cpu, io_some, io_full)
    rows = linux_vitals.wait_rows(70.0, 12, str(tmp_path), lambda *a: ["backup"])
    assert [r["status"] for r in rows] == want
    assert all(("backup" in r["detail"]) == (r["status"] != "pass") for r in rows)


def test_without_psi_the_load_row_stays(tmp_path):
    assert linux_vitals.wait_rows(1.0, 4, str(tmp_path)) == []


@pytest.mark.skipif(not os.path.isdir("/proc/self"), reason="Linux")
def test_busiest_names_a_program_that_works():
    import subprocess
    import sys
    p = subprocess.Popen([sys.executable, "-c", "while True: pass"])
    try:
        time.sleep(0.3)
        with open(f"/proc/{p.pid}/comm") as f:
            assert f.read().strip() in linux_vitals.busiest(key="cpu", top=50)
    finally:
        p.kill()
        p.wait()


# ── what `aegis gc` must not take by itself ──

DAY = 86400


def _aged(top, days):
    t = time.time() - days * DAY
    for root, dirs, files in os.walk(top):
        for n in files + dirs:
            os.utime(os.path.join(root, n), (t, t))


def test_pycache_of_a_project_in_use_is_left(tmp_path):
    for name in ("live", "dead"):
        _f(tmp_path / name / ".git/logs/HEAD")
        _f(tmp_path / name / "pkg/deep/__pycache__/a.pyc")
        _f(tmp_path / name / "other/main.py")
    _aged(tmp_path, 60)
    os.utime(tmp_path / "live/other/main.py")                 # edited elsewhere in the same repository
    r = gcmod._find_pycache(14, gcmod._walk_projects([tmp_path]))
    assert r["paths"] == [str(tmp_path / "dead/pkg/deep/__pycache__")]


def test_a_commit_in_a_worktree_counts_as_work(tmp_path):
    main, tree = tmp_path / "main", tmp_path / "tree"
    _f(main / ".git/worktrees/tree/logs/HEAD")
    _f(main / ".git/worktrees/tree/HEAD")
    _f(tree / ".git", f"gitdir: {main / '.git/worktrees/tree'}\n")
    _f(tree / "web/package.json")
    _aged(tmp_path, 60)
    assert gcmod._project_active(tree / "web", time.time() - 14 * DAY) is False
    os.utime(main / ".git/worktrees/tree/logs/HEAD")
    assert gcmod._project_active(tree / "web", time.time() - 14 * DAY) is True


def test_environments_and_containers_are_asked_one_by_one(tmp_path, monkeypatch, capsys):
    npm = {"name": "npm cache", "size": 5000, "count": 1, "paths": [], "action": "delete"}
    venv = {"name": "Stale venvs (>14d)", "size": 9000, "count": 1, "paths": [], "action": "delete", "optional": True}
    monkeypatch.setattr(gcmod, "collect", lambda say=None: {"categories": [npm, venv], "stores": [], "complete": True})
    got = {}
    monkeypatch.setattr(gcmod, "_execute_gc", lambda cats, *a: got.update(all=[c["name"] for c in cats]))
    monkeypatch.setattr(gcmod, "_interactive_gc", lambda cats, *a: got.update(ask=[c["name"] for c in cats]))
    gcmod.run_gc(all_gc=True, force_yes=True)
    gcmod.run_gc(clean=True)
    assert got == {"all": ["npm cache"], "ask": ["npm cache", "Stale venvs (>14d)"]}


def test_a_removed_environment_leaves_its_package_list(tmp_path, monkeypatch):
    monkeypatch.setattr(gcmod, "MACMON_DIR", tmp_path / "state")
    v = tmp_path / "app/.venv"
    _f(v / "pyvenv.cfg")
    for d in ("requests-2.32.0", "typing_extensions-4.12.2"):
        _f(v / f"lib/python3.12/site-packages/{d}.dist-info/METADATA")
    gcmod._keep_package_list(v)
    text = next((tmp_path / "state/venvs").iterdir()).read_text()
    assert text.splitlines()[1:] == ["requests==2.32.0", "typing_extensions==4.12.2"]
