"""aegis relief closes idle build servers, and nothing else."""
import json
import os
import subprocess
import sys
import time

import psutil
import pytest

from macmon_core import relief

GRADLE = "org.gradle.launcher.daemon.bootstrap.GradleDaemon"
KOTLIN = "org.jetbrains.kotlin.daemon.KotlinCompileDaemon"
linux = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Python cannot pass for java: it renames itself on macOS, and Windows has no argv[0]")


def test_a_server_is_recognised_by_its_main_class_only():
    assert relief.server(["/opt/jdk/bin/java", "-Xmx2g", "-cp", "x.jar", GRADLE, "8.14"]) == "Gradle"
    assert relief.server(["C:\\jdk\\bin\\java.exe", KOTLIN]) == "Kotlin"
    for argv in ([], ["java"], ["grep", GRADLE], ["claude", "-p", f"why does {GRADLE} hold memory"], ["code", GRADLE],
                 ["java", "-jar", "android-studio.jar"], ["java", f"-Dnote={GRADLE}", "Main"], ["zsh", "-c", GRADLE]):
        assert relief.server(argv) == "", argv


class Fake:
    """A process as step() sees it."""
    pid, status_, conns, env, kids, cpu = 4242, "sleeping", 0, {}, (), 5.0
    argv = ["java", GRADLE]
    ended = False

    def cmdline(self): return self.argv
    def create_time(self): return 1000.0
    def cpu_times(self): return type("T", (), {"user": self.cpu, "system": 0})()
    def environ(self): return self.env
    def status(self): return self.status_
    def children(self, recursive=False): return self.kids
    def net_connections(self, kind="inet"):
        return [type("C", (), {"status": psutil.CONN_ESTABLISHED})()] * self.conns
    def terminate(self): self.ended = True
    def wait(self, timeout=None): return 0


@pytest.fixture
def fake(monkeypatch):
    p = Fake()
    monkeypatch.setattr(relief, "find", lambda: [] if p.ended else [(p, "Gradle")])
    monkeypatch.setattr(relief, "_held", lambda p: 10 ** 9)
    return p


def passes(p, minutes, short=True, seen=None, start=0.0, act=True, each=lambda p, i: None):
    rows = []
    for i in range(int(minutes / 2) + 1):
        each(p, i)
        seen, rows = relief.step(seen or {}, start + i * 120, short, act)
        if p.ended:
            return i * 2, seen, rows
    return None, seen, rows


def test_closed_after_ten_idle_minutes_when_memory_is_short_thirty_otherwise(fake):
    assert passes(fake, 60)[0] == 10
    fake.ended = False
    assert passes(fake, 60, short=False)[0] == 30


def test_the_first_pass_never_closes_anything(fake):
    seen, rows = relief.step({}, 1e9, True)
    assert not fake.ended and rows[0]["idle_s"] == 0 and seen


def test_a_scan_closes_nothing(fake):
    end, _, rows = passes(fake, 20, act=False)
    assert end is None and rows[0]["due"] and not rows[0]["closed"]


@pytest.mark.parametrize("change,why", [
    ({"conns": 1}, "in use"), ({"env": {"FIN_DE_TRAVAIL": "garder"}}, "asked to be kept"),
    ({"status_": psutil.STATUS_STOPPED}, "paused")])
def test_kept_however_long(fake, change, why):
    for k, v in change.items():
        setattr(fake, k, v)
    end, _, rows = passes(fake, 240)
    assert end is None and rows[0]["why"] == why


def test_kept_while_it_runs_someone_s_program_but_not_for_its_own_workers(fake):
    app = Fake()
    app.argv = ["java", "com.example.Server"]
    fake.kids = (app,)
    assert passes(fake, 60)[0] is None
    kotlin, worker = Fake(), Fake()
    kotlin.argv, worker.argv = ["java", KOTLIN], ["java", relief.WORKER, "Gradle Test Executor 1"]
    fake.kids = (kotlin, worker)
    assert passes(fake, 60)[0] == 10


def test_a_build_starts_the_count_again(fake):
    def build(p, i):
        p.cpu += 60 if i == 4 else 0.1          # a daemon at rest still ticks a little
    assert passes(fake, 60, each=build)[0] == 18


def test_a_pause_does_not_count_and_does_not_start_the_count_again(fake):
    """The regulator pauses the same idle server every few minutes: seen on a real machine."""
    def pause(p, i):
        p.status_ = psutil.STATUS_STOPPED if i % 3 == 2 else "sleeping"
    assert passes(fake, 60, each=pause)[0] == 14


def test_after_a_sleep_or_a_clock_change_idle_time_is_unknown(fake):
    _, seen, _ = passes(fake, 8)
    relief.step(seen, 480 + relief.GAP_S + 1, True)
    assert not fake.ended
    relief.step(seen, 10.0, True)
    assert not fake.ended


def test_a_build_that_comes_at_the_last_moment_saves_it(fake, monkeypatch):
    _, seen, _ = passes(fake, 8)
    answers = iter(["", "in use"])
    monkeypatch.setattr(relief, "why_kept", lambda p: next(answers))
    seen, rows = relief.step(seen, 600, True)
    assert not fake.ended and rows[0]["why"] == "in use" and seen


def test_what_cannot_be_read_is_kept(fake):
    def refuse(kind="inet"):
        raise psutil.AccessDenied(fake.pid)
    fake.net_connections = refuse
    assert passes(fake, 60)[2][0]["why"] == "not readable" and not fake.ended


@linux
def test_for_real_only_the_idle_server_ends(tmp_path, monkeypatch):
    """Real processes: an idle server, one with a client, an editor and an AI session quoting its name."""
    code = ("import socket,sys,time\ns=socket.create_server(('127.0.0.1',0))\n"
            "print(s.getsockname()[1],flush=True)\nc=s.accept()[0] if sys.argv[1]=='client' else 0\ntime.sleep(60)")
    env = {k: v for k, v in os.environ.items() if k != relief.KEEP}

    def start(name, *args):
        return subprocess.Popen([name, "-c", code, *args], executable=sys.executable, stdout=subprocess.PIPE, text=True, env=env)
    import socket
    idle, used = start("java", "idle", GRADLE), start("java", "client", GRADLE)
    editor, agent = start("code", "x", GRADLE), start("claude", "x", GRADLE)
    everyone = [idle, used, editor, agent]
    ports = [int(p.stdout.readline()) for p in everyone]
    client = socket.create_connection(("127.0.0.1", ports[1]))
    mine = {p.pid for p in everyone}
    real = relief.find
    monkeypatch.setattr(relief, "find", lambda: [(p, w) for p, w in real() if p.pid in mine])   # never this machine's own
    monkeypatch.setattr(relief, "STATE", tmp_path / "relief.json")
    monkeypatch.setattr(relief, "LOG", tmp_path / "relief.jsonl")
    try:
        assert {p.pid for p, _ in relief.find()} == {idle.pid, used.pid}
        now, seen = time.time(), {}
        for i in range(6):
            seen, rows = relief.step(seen, now + i * 120, True)
        relief._write(seen, rows, now)
        assert idle.wait(5) is not None
        assert [p.poll() for p in (used, editor, agent)] == [None] * 3
        assert {r["pid"]: r["why"] for r in rows} == {idle.pid: "", used.pid: "in use"}
        assert json.loads(relief.LOG.read_text())["pid"] == idle.pid and list(relief._load()) == list(seen)
    finally:
        client.close()
        for p in everyone:
            p.kill()
            p.wait()


def test_a_broken_state_file_is_a_fresh_start(tmp_path, monkeypatch):
    monkeypatch.setattr(relief, "STATE", tmp_path / "s.json")
    for text in ("", "[]", '{"1:2": [1]}', '{"1:2": ["x", 1, 2]}', "{"):
        relief.STATE.write_text(text)
        assert relief._load() == {}


def test_the_timer_runs_this_engine():
    u = relief.units(["/usr/local/bin/aegis", "relief"], "/home/x/engine 100%")
    assert "ExecStart=/usr/local/bin/aegis relief\n" in u["aegis-relief.service"]
    assert 'Environment="AEGIS_ENGINE=/home/x/engine 100%%"' in u["aegis-relief.service"]
    assert "OnUnitActiveSec=2min" in u["aegis-relief.timer"]


@pytest.mark.parametrize("name", ["claude", "claude.exe", "codex.exe"])
def test_an_ai_session_is_protected_by_all_its_names(name):
    from macmon_core import aegis
    assert name in aegis._NEVER_TOUCH_NAME_EXACT


def test_the_windows_task_runs_every_two_minutes_as_the_user():
    import xml.etree.ElementTree as ET
    x = relief.task_xml(["C:\\A & B\\pythonw.exe", "C:\\A & B\\macmon.py", "relief"], "PC\\dev")
    root = ET.fromstring(x.split("?>", 1)[1])
    text = {e.tag.rpartition("}")[2]: e.text for e in root.iter()}
    assert text["Interval"] == "PT2M" and text["UserId"] == "PC\\dev" and text["RunLevel"] == "LeastPrivilege"
    assert text["Command"] == "C:\\A & B\\pythonw.exe" and text["Arguments"].endswith("relief")
