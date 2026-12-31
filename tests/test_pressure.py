"""The pressure regulator on a fake machine: what it moves, what it pauses, and above all what it leaves alone."""
import pytest

from macmon_core import pressure as pr

VS = "/user.slice/app.slice/app-code-1.scope"
OK, STALL = {"full": 0.0, "ram": .5, "swap": .5}, {"full": 40.0, "ram": .1, "swap": .0}


def proc(ppid, name, cg=VS, nice=0, rss=0, start=1, cmd=None):
    return {"ppid": ppid, "name": name, "cmd": cmd or name, "nice": nice, "ticks": 0, "rss": int(rss), "start": start, "cg": cg}


def batch(unit):
    return f"/user.slice/{pr.SLICE}/{unit}"


class Fake:
    slice = pr.SLICE

    def __init__(self, procs, mem=OK):
        self.dead = []
        self.procs, self.mem, self.calls, self.ok, self.thaws, self.moves = procs, mem, [], True, True, True

    def processes(self):
        return self.procs

    def memory(self):
        return self.mem

    def demote(self, pids, label):
        self.calls.append(("demote", sorted(pids)))
        if not self.moves:
            return None
        for p in pids:
            self.procs[p]["cg"] = batch(f"aegis-{label}.scope")
        return f"aegis-{label}.scope"

    def freeze(self, u):
        self.calls.append(("freeze", u))
        return self.ok

    def thaw(self, u):
        self.calls.append(("thaw", u))
        return self.thaws

    def expendable(self, pid):
        self.calls.append(("oom", pid))

    def held_dead(self):
        return self.dead

    def end(self, pid):
        self.calls.append(("end", pid))
        self.dead = []

    def relief(self):
        self.calls.append(("relief", None))
        return True

    def notify(self, msg, urgency):
        self.calls.append(("notify", urgency))

    def did(self, kind):
        return [c[1] for c in self.calls if c[0] == kind]


def run(reg, n, t=1000.0):
    for i in range(n):
        reg.step(t + i * 5)
    return t + n * 5


def slice_of(*units):
    return {20 + i: proc(1, n, cg=batch(u), rss=r, start=s) for i, (u, n, r, s) in enumerate(units)}


def two(name="python", mem=STALL):
    return Fake(slice_of(("a.scope", "python", 1, 1), ("b.scope", name, 9e9, 2)), mem)


def test_a_heavy_tree_of_an_agent_is_moved_once_and_the_agent_stays():
    h = Fake({10: proc(1, "claude"), 11: proc(10, "bash"), 12: proc(11, "python", rss=2e9), 13: proc(10, "node")})
    reg = pr.Regulator(h)
    t = run(reg, pr.SUSTAIN - 1)
    assert h.did("demote") == []
    run(reg, 6, t)
    assert h.did("demote") == [[11, 12]]
    assert set(h.did("oom")) == {11, 12}


def test_a_failed_move_is_tried_again_later():
    h = Fake({10: proc(1, "claude"), 11: proc(10, "python", rss=2e9)})
    h.moves = False
    run(pr.Regulator(h), 2 * pr.SUSTAIN)
    assert len(h.did("demote")) == 2


def test_after_a_refusal_the_other_moves_wait_for_the_next_step():
    h = Fake({10: proc(1, "claude"), 11: proc(10, "python", rss=2e9), 12: proc(10, "node", rss=2e9)})
    h.moves = False
    reg = pr.Regulator(h)
    t = run(reg, pr.SUSTAIN)
    assert h.did("demote") == [[11]]
    run(reg, 1, t)
    assert h.did("demote") == [[11], [12]]


def test_the_pause_comes_before_the_clean_up():
    h = two()
    run(pr.Regulator(h), 1)
    kinds = [k for k, _ in h.calls]
    assert kinds.index("freeze") < kinds.index("relief")


@pytest.mark.parametrize("why", [pr.subprocess.TimeoutExpired("systemctl", 3), FileNotFoundError("systemctl")])
def test_a_slow_or_missing_systemd_is_a_no_never_a_lost_step(monkeypatch, why):
    def late(*a, **kw):
        raise why
    monkeypatch.setattr(pr.subprocess, "run", late)
    h = pr.Host(relief="clean.service")
    assert h.relief() is False and h.demote([1], "x") is None
    h.prepare()


def test_processor_use_counts_too():
    h = Fake({10: proc(1, "claude"), 11: proc(10, "pytest")})
    reg = pr.Regulator(h)
    for i in range(6):
        h.procs[11]["ticks"] = i * 5 * 100      # one full core
        reg.step(1000 + i * 5, hz=100)
    assert h.did("demote") == [[11]]


@pytest.mark.parametrize("name,cmd,cg", [
    ("node", "node some-mcp-server.js", VS), ("chrome", "chrome file.html", VS), ("claude", "claude -p x", VS),
    ("python", "python job.py", "/user.slice/app.slice/walls.service")])
def test_never_moved(name, cmd, cg):
    h = Fake({10: proc(1, "claude"), 11: proc(10, name, cg=cg, rss=9e9, cmd=cmd)})
    run(pr.Regulator(h), 8)
    assert h.did("demote") == []


def test_background_work_outside_an_agent_moves_but_the_editor_does_not():
    h = Fake({5: proc(1, "code", rss=9e9), 6: proc(5, "bash"), 7: proc(6, "python", nice=15, rss=2e9), 8: proc(7, "ffmpeg", nice=15)})
    run(pr.Regulator(h), 5)
    assert h.did("demote") == [[7, 8]]


def test_stall_pauses_the_biggest_and_never_the_oldest():
    h = Fake(slice_of(("old.scope", "python", 9e9, 1), ("big.scope", "python", 5e9, 2), ("small.scope", "node", 1e9, 3)), STALL)
    run(pr.Regulator(h), 5)
    assert h.did("freeze") == ["big.scope", "small.scope"]


@pytest.mark.parametrize("cmd,name", [
    ("claude --resume", "claude"), ("/usr/bin/claude", "claude"), ("-zsh", "zsh"), ("node server.js", "node"),
    ("/usr/lib/node_modules/@anthropic-ai/claude-code/bin/claude.exe --session-id 1", "claude"),
    ("node /usr/lib/node_modules/@anthropic-ai/claude-code/cli.js -p x", "claude"),
    ("node build.js /home/x/@anthropic-ai/claude-code/", "node")])
def test_an_ai_session_is_known_by_all_its_names(cmd, name):
    assert pr.program(cmd) == name


def test_an_ai_session_already_in_the_slice_is_never_paused_nor_the_first_to_go(tmp_path):
    """Seen on a real machine: `claude.exe`, moved with the work it had started, was paused twice in an hour."""
    h = Fake(slice_of(("old.scope", "python", 1, 1), ("agent.scope", pr.program("/x/claude.exe -p"), 9e9, 2)), STALL)
    run(pr.Regulator(h), 5)
    assert h.did("freeze") == [] and h.did("oom") and 21 not in h.did("oom")


def test_a_big_group_that_does_nothing_is_paused_after_one_that_works():
    """An idle build server of 4 GB was paused first, 40 times a day, and it relieved nothing."""
    h = Fake(slice_of(("old.scope", "python", 1, 1), ("idle.scope", "java", 5e9, 2), ("busy.scope", "node", 1e9, 3)))
    reg = pr.Regulator(h)
    for i in range(4):
        h.mem = STALL if i >= 2 else OK
        h.procs[22]["ticks"] += 100
        reg.step(1000.0 + i * 5)
    assert h.did("freeze") == ["busy.scope", "idle.scope"]


def test_no_pause_without_a_stall_even_with_a_full_swap():
    h = two(mem={"full": 0.0, "ram": .3, "swap": 0.0})
    run(pr.Regulator(h), 5)
    assert h.did("freeze") == []


@pytest.mark.parametrize("name", ["git", "ssh", "rsync", "pg_dump", "apt", "claude"])
def test_never_paused(name):
    h = two(name)
    run(pr.Regulator(h), 5)
    assert h.did("freeze") == []


def test_resumes_when_memory_is_back():
    h = two()
    reg = pr.Regulator(h)
    t = run(reg, 1)
    h.mem = OK
    run(reg, pr.CALM_TICKS, t)
    assert h.did("thaw") == ["b.scope"] and reg.frozen == {}


def test_a_pause_is_bounded_and_followed_by_a_rest():
    h = two()
    run(pr.Regulator(h), 1 + pr.PAUSE_MAX_S // 5 + 5)
    assert h.did("freeze") == ["b.scope"] and h.did("thaw") == ["b.scope"]


def test_recorded_before_the_freeze_and_resumed_after_a_crash():
    h, saved = two(), []
    pr.Regulator(h, save=lambda f: (saved.append(dict(f)), h.calls.append(("save", dict(f))))).step(1000)
    assert [c[0] for c in h.calls if c[0] in ("save", "freeze")] == ["save", "freeze"]
    pr.Regulator(h, frozen=saved[-1]).resume_all(2000, "restart")
    assert h.did("thaw") == ["b.scope"]


def test_a_failed_resume_keeps_its_record():
    h = two()
    reg = pr.Regulator(h, frozen={"b.scope": 1.0})
    h.thaws = False
    reg.resume_all(2000, "asked")
    assert reg.frozen == {"b.scope": 1.0}


def test_a_failed_freeze_is_undone():
    h = two()
    h.ok = False
    reg = pr.Regulator(h)
    reg.step(1000)
    assert h.did("thaw") == ["b.scope"] and reg.frozen == {}


def test_memory_reader(tmp_path):
    (tmp_path / "proc/pressure").mkdir(parents=True)
    (tmp_path / "proc/pressure/memory").write_text("some avg10=9.0 avg60=1 avg300=1 total=1\nfull avg10=7.5 avg60=1 avg300=1 total=1\n")
    (tmp_path / "proc/meminfo").write_text("MemTotal: 100 kB\nMemAvailable: 25 kB\nSwapTotal: 10 kB\nSwapFree: 1 kB\n")
    host = pr.Host.__new__(pr.Host)
    host.root = str(tmp_path)
    assert host.memory() == {"full": 7.5, "ram": .25, "swap": .1}


def test_the_real_freezer_writes_the_kernel_file(tmp_path):
    host = pr.Host.__new__(pr.Host)
    host.root, host.uid, host.slice = str(tmp_path), 7, "work-batch.slice"
    d = tmp_path / "sys/fs/cgroup/user.slice/user-7.slice/user@7.service/work.slice/work-batch.slice/a.scope"
    d.mkdir(parents=True)
    (d / "cgroup.freeze").write_text("0")
    assert host.freeze("a.scope") and (d / "cgroup.freeze").read_text() == "1"
    assert host.thaw("a.scope") and (d / "cgroup.freeze").read_text() == "0"
    assert not host.freeze("gone.scope") and host.thaw("gone.scope")     # nothing left to resume


def test_a_stall_cleans_up_once_and_tells_once_then_warns_if_it_lasts():
    h = two()
    reg = pr.Regulator(h)
    t = run(reg, 3)
    assert len(h.did("relief")) == 1 and h.did("notify") == ["normal"]
    run(reg, 1 + pr.LONG_STALL_S // 5, t)
    assert len(h.did("relief")) == 1 and h.did("notify") == ["normal", "critical"]


def test_the_clean_up_starts_before_any_pause():
    h = two(mem={"full": pr.STRAIN, "ram": .3, "swap": .3})
    run(pr.Regulator(h), 3)
    assert len(h.did("relief")) == 1 and h.did("freeze") == [] and h.did("notify") == []


def test_a_calm_machine_is_left_alone():
    h = two(mem=OK)
    run(pr.Regulator(h), 5)
    assert not any(h.did(k) for k in ("relief", "notify", "freeze", "thaw"))


def test_a_broken_notifier_does_not_stop_the_regulator():
    h, seen = two(), []
    h.notify = lambda *a: 1 / 0
    pr.Regulator(h, log=seen.append).step(1000)
    assert h.did("freeze") == ["b.scope"] and any("notice" in str(e.get("why")) for e in seen)


@pytest.mark.parametrize("lang,word", [("fr", "pause"), ("en", "hold")])
def test_the_notice_is_plain(lang, word):
    from macmon_core import notices
    n = notices.compose("Aegis pressure", "Paused background work, memory was stalling", lang)
    assert word in n.title and "2 minutes" in n.body


def test_an_app_blocked_by_its_crash_reporter_is_freed_once():
    h = two(mem=OK)
    h.dead = [(50, 51)]
    reg = pr.Regulator(h)
    t = run(reg, pr.STUCK_TICKS - 1)
    assert h.did("end") == []                   # a real report takes a few seconds: leave it
    run(reg, 5, t)
    assert h.did("end") == [51] and h.did("notify") == ["normal"]


@pytest.mark.parametrize("state,tracer,expected", [
    ("Z", "/opt/app/chrome_crashpad_handler", [(50, 51)]), ("Z", "/usr/bin/gdb", []), ("S", "/opt/app/chrome_crashpad_handler", [])])
def test_only_a_dead_process_held_by_a_crash_reporter(tmp_path, state, tracer, expected):
    import os
    for pid, st, cmd in ((50, state, ""), (51, "S", tracer)):
        d = tmp_path / f"proc/{pid}"
        d.mkdir(parents=True)
        (d / "stat").write_text(f"{pid} (my app) {st} 1 1")
        (d / "status").write_text(f"Name:\tx\nTracerPid:\t{51 if pid == 50 else 0}\n")
        (d / "cmdline").write_text(cmd + "\0--x\0")
    host = pr.Host.__new__(pr.Host)
    host.root, host.uid = str(tmp_path), os.stat(tmp_path).st_uid
    assert host.held_dead() == expected


# these read a fake /proc or cgroup tree: Windows never runs that half
kernel_files = pytest.mark.skipif(__import__("sys").platform == "win32", reason="reads Linux kernel files")


def small_proc(tmp_path, full=0.0):
    import os
    (tmp_path / "proc/pressure").mkdir(parents=True, exist_ok=True)
    (tmp_path / "proc/pressure/memory").write_text(f"full avg10={full} avg60=1 avg300=1 total=1\n")
    (tmp_path / "proc/meminfo").write_text("MemTotal: 100 kB\nMemAvailable: 90 kB\n")

    def put(pid, name, cmd, cg, state="S", start=7):
        d = tmp_path / f"proc/{pid}"
        d.mkdir(exist_ok=True)
        (d / "stat").write_text(f"{pid} ({name}) {state} 1 " + "0 " * 9 + "3 4 0 0 0 5 0 0 " + f"{start} 0 2 0 0")
        (d / "cmdline").write_text(cmd.replace(" ", "\0") + "\0")
        (d / "cgroup").write_text(f"0::{cg}\n")
    host = pr.Host(root=str(tmp_path))
    host.uid = os.stat(tmp_path).st_uid
    return host, put


@kernel_files
def test_a_step_remembers_a_process_but_never_after_it_became_another(tmp_path):
    h, put = small_proc(tmp_path)
    put(60, "python3", "python3 build.py", "/a.slice/x.scope")
    h.memory()
    first = h.processes()[60]
    assert first["name"] == "python3" and first["cg"] == "/a.slice/x.scope" and first["ticks"] == 7 and first["start"] == 7
    read = []
    real = h.read
    h.read = lambda path: read.append(path) or real(path)
    assert h.processes()[60] == first and not [p for p in read if "cmdline" in p or "cgroup" in p]
    put(60, "git", "git push", "/a.slice/x.scope")                      # same process, another program
    assert h.processes()[60]["name"] == "git"
    put(60, "git", "rsync a b", "/a.slice/x.scope", start=8)            # number used again
    assert h.processes()[60]["name"] == "rsync"


@kernel_files
def test_what_is_remembered_is_read_again_in_time_and_at_once_when_memory_is_short(tmp_path):
    h, put = small_proc(tmp_path)
    put(60, "sh", "sh a", "/a.slice/x.scope")
    h.memory()
    h.processes()
    put(60, "sh", "sh b", "/a.slice/y.scope")
    small_proc(tmp_path, full=pr.ASK_FULL)
    h.memory()
    assert h.processes()[60]["cg"] == "/a.slice/y.scope"
    small_proc(tmp_path)
    h.memory()
    put(60, "sh", "sh c", "/a.slice/z.scope")
    assert [h.processes()[60]["cmd"] for _ in range(pr.RECHECK)][-1] == "sh c"


@pytest.mark.parametrize("m", [(pr.FULL_HIGH, .9, 1.0), (0, pr.FREE_MIN - .01, 0.0), (0, pr.DIRE_RAM - .01, 1.0)])
def test_whatever_may_pause_was_read_in_full_by_the_same_step(tmp_path, m):
    """Every threshold that pauses lies beyond the one that reads everything, and both use one reading."""
    assert m[0] >= pr.ASK_FULL or m[1] < pr.ASK_RAM
    h, put = small_proc(tmp_path)
    calls = []
    h.memory = lambda: calls.append("memory") or {"full": m[0], "ram": m[1], "swap": m[2]}
    h.processes = lambda: calls.append("processes") or {}
    h.held_dead = lambda: []
    pr.Regulator(h).step(1000.0)
    assert calls == ["memory", "processes"]


@kernel_files
def test_a_process_that_dies_between_two_sweeps_is_still_seen(tmp_path):
    h, put = small_proc(tmp_path)
    put(51, "chrome_crashpad", "/opt/app/chrome_crashpad_handler --x", "/s.scope")
    put(50, "app", "app", "/s.scope")
    (tmp_path / "proc/50/status").write_text("TracerPid:\t51\n")
    h.processes()
    assert h.held_dead() == []
    put(50, "app", "", "/s.scope", state="Z")
    h.processes()
    assert h.held_dead() == [(50, 51)]


# ── macOS and Windows: the same rules, other hands ───────────────────────

class P:
    """A psutil process of a small fake machine."""
    log: list = []

    def __init__(self, pid, ppid, argv, start=1.0):
        self.pid, self._ppid, self.argv, self.start = pid, ppid, argv, start

    def create_time(self): return self.start
    def username(self): return "me"
    def cmdline(self): return self.argv
    def name(self): return "x"
    def ppid(self): return self._ppid
    def cpu_times(self): return type("T", (), {"user": 1.0, "system": .5})
    def memory_info(self): return type("M", (), {"rss": 2e9})
    def suspend(self): P.log.append(("suspend", self.pid))
    def resume(self): P.log.append(("resume", self.pid))

    def nice(self, v=None):
        if v is not None:
            P.log.append(("nice", self.pid))
        return 0

    def oneshot(self):
        import contextlib
        return contextlib.nullcontext()


@pytest.fixture
def portable(monkeypatch, tmp_path):
    from macmon_core import pressure_host as ph
    table = {p.pid: p for p in (P(1, 0, ["/Applications/Some Editor.app/bin/claude"]), P(2, 1, ["zsh"]),
                                P(3, 2, ["C:\\Tools\\Node.EXE", "build"]), P(9, 0, ["other"]))}

    def one(pid=None):
        if pid is None:
            return table[1]
        if pid not in table:
            raise ph.psutil.NoSuchProcess(pid)
        return table[pid]
    monkeypatch.setattr(ph.psutil, "Process", one)
    monkeypatch.setattr(ph.psutil, "process_iter", lambda: list(table.values()))
    P.log = []
    return ph, ph.PortableHost(pr.SLICE, groups=tmp_path / "g.json"), table


def test_portable_moves_what_the_agent_started_and_children_follow(portable):
    ph, h, table = portable
    procs = h.processes()
    assert procs[1]["name"] == "claude" and procs[3]["name"] == "node"
    assert pr.roots(procs, pr.SLICE) == [2]
    unit = h.demote([2, 3], "2-100")
    assert P.log == [("nice", 2), ("nice", 3)]
    table[4] = P(4, 3, ["cc"])
    procs = h.processes()
    assert all(procs[p]["cg"] == f"/{pr.SLICE}/{unit}" for p in (2, 3, 4)) and pr.roots(procs, pr.SLICE) == []
    assert procs[9]["cg"] == procs[1]["cg"] == "/session.scope"


def test_portable_pause_survives_a_crash_and_never_touches_a_reused_pid(portable):
    ph, h, table = portable
    h.processes()
    unit = h.demote([2, 3], "2-100")
    assert h.freeze(unit) and P.log[-2:] == [("suspend", 2), ("suspend", 3)]
    table[3] = P(3, 0, ["someone else"], start=50.0)
    after = ph.PortableHost(pr.SLICE, groups=h.file)        # a new regulator, nothing in memory
    P.log = []
    assert after.thaw(unit) and P.log == [("resume", 2)] and after._saved() == {}


@pytest.mark.parametrize("platform,level,avail,full", [("darwin", 1, .02, 0), ("darwin", 2, .3, 5), ("darwin", 4, .3, 20),
                                                       ("win32", 0, .5, 0), ("win32", 0, .07, 5), ("win32", 0, .03, 20)])
def test_portable_memory_verdict(portable, monkeypatch, platform, level, avail, full):
    ph, h, _ = portable
    monkeypatch.setattr(ph.sys, "platform", platform)
    monkeypatch.setattr(ph, "mac_level", lambda: level)
    monkeypatch.setattr(ph.psutil, "virtual_memory", lambda: type("V", (), {"available": avail * 100, "total": 100}))
    assert h.memory()["full"] == full


def test_start_at_login_files():
    import plistlib
    import xml.dom.minidom

    from macmon_core import pressure_host as ph
    cmd = ["/Dev & Co/python", "macmon.py", "pressure", "--watch"]
    d = plistlib.loads(ph.plist(cmd))
    assert d["ProgramArguments"] == cmd and d["KeepAlive"] and d["RunAtLoad"]
    x = ph.task_xml(cmd, "PC\\me")
    xml.dom.minidom.parseString(x.replace('encoding="UTF-16"', ""))
    assert "LogonTrigger" in x and "PT1M</Interval><StopAt" not in x and "PT0S" in x and "RestartOnFailure" in x
    assert "ExecStart='/Dev & Co/python' macmon.py pressure --watch" in ph.service(cmd)


def _python():
    """The interpreter itself: in a Windows venv python.exe only starts another process, which does the work."""
    import sys
    return getattr(sys, "_base_executable", None) or sys.executable


def _until(true, seconds=20):
    import time
    end = time.time() + seconds
    while time.time() < end:
        if true():
            return True
        time.sleep(.2)
    return False


def test_real_processes_can_be_paused_and_resumed(tmp_path):
    """On the machine the tests run on, whatever it is (Linux goes through psutil here as well)."""
    import subprocess

    from macmon_core import pressure_host as ph
    kid = subprocess.Popen([_python(), "-c", "while True: pass"])
    try:
        h = ph.PortableHost(pr.SLICE, groups=tmp_path / "g.json")
        assert kid.pid in h.processes()
        unit = h.demote([kid.pid], "t")

        def ticks():
            import time
            a = h.processes()[kid.pid]["ticks"]
            time.sleep(.6)
            return h.processes()[kid.pid]["ticks"] - a
        assert _until(lambda: ticks() > 0)
        assert h.freeze(unit) and ticks() <= 2
        assert h.thaw(unit) and _until(lambda: ticks() > 0)
    finally:
        kid.kill()
        kid.wait()


def test_the_whole_regulator_on_real_processes(tmp_path, monkeypatch):
    """An agent starts two busy jobs; memory "stalls": one is paused, then runs again. Real processes, own tree only."""
    import subprocess
    import sys
    import time

    from macmon_core import pressure_host as ph
    monkeypatch.setattr(pr, "HOT_CORES", 0.0)       # the test machine may be too busy to give a job its core
    burn = "while True: pass"
    agent = subprocess.Popen([_python(), "-c", "import subprocess, sys, time\n"
                              f"k = [subprocess.Popen([sys.executable, '-c', {burn!r}]) for _ in range(2)]\n"
                              "print(*[p.pid for p in k], flush=True)\ntime.sleep(60)"], stdout=subprocess.PIPE, text=True)
    jobs = [int(x) for x in agent.stdout.readline().split()]
    try:
        h = ph.PortableHost(pr.SLICE, groups=tmp_path / "g.json")
        everyone, mem, events = h.processes, [OK], []
        mine = {agent.pid, *jobs}

        def processes():
            out = {pid: p for pid, p in everyone().items() if pid in mine}
            out[agent.pid]["name"] = "claude"
            return out
        h.processes, h.memory, h.notify = processes, lambda: mem[0], lambda *_: None
        r = pr.Regulator(h, events.append)

        def run(n):
            for _ in range(n):
                r.step(time.time(), h.hz)
                time.sleep(.4)
        for _ in range(10):
            run(1)
            if len(events) == 2:
                break
        assert [e["kind"] for e in events] == ["demote", "demote"], events
        mem[0] = STALL
        run(2)
        assert [e["kind"] for e in events[2:]] == ["pause"] and len(r.frozen) == 1
        mem[0] = OK
        run(4)
        assert events[-1]["kind"] == "resume" and not r.frozen
        before = {j: everyone()[j]["ticks"] for j in jobs}
        assert _until(lambda: all(everyone()[j]["ticks"] > before[j] for j in jobs))
    finally:
        for j in jobs:
            try:
                ph.psutil.Process(j).kill()
            except ph.psutil.Error:
                pass
        agent.kill()
        agent.wait()
        agent.stdout.close()


# ── with a judge: the safety net of another tool ─────────────────────────

def judged(verdicts, mem=STALL, units=("b.scope", "c.scope"), theirs=()):
    h = Fake(slice_of(("a.scope", "python", 1, 1), *((u, "python", 9e9 - i, 2 + i) for i, u in enumerate(units))), mem)
    h.judge, h.peer, h.asked, h.held_by_peer = "judge", "file", [], set(theirs)
    h.verdict = lambda u: h.asked.append(u) or verdicts.get(u, 2)
    h.theirs = lambda now: h.held_by_peer
    return h


TIGHT = {"full": 15.0, "ram": .2, "swap": .1}       # stalls, but far from the end


def test_a_declared_group_is_paused_before_a_bigger_undeclared_one():
    h = judged({"b.scope": 1, "c.scope": 0})
    pr.Regulator(h).step(1000.0)
    assert h.did("freeze") == ["c.scope"]


@pytest.mark.parametrize("mem, wait, paused", [
    (TIGHT, 300, []), ({**TIGHT, "full": 25.0}, 25, []), ({**TIGHT, "full": 25.0}, 30, ["b.scope"]),
    ({**TIGHT, "ram": .029}, 0, ["b.scope"])])
def test_undeclared_work_waits_only_as_a_last_resort(mem, wait, paused):
    h = judged({"b.scope": 1, "c.scope": 1}, mem)
    reg = pr.Regulator(h)
    for t in range(0, wait + 1, 5):
        reg.step(1000.0 + t)
    assert h.did("freeze") == paused


def test_the_last_resort_must_last_without_a_break():
    h = judged({"b.scope": 1}, {**TIGHT, "full": 30.0})
    reg = pr.Regulator(h)
    t = run(reg, 5)
    h.mem = TIGHT
    t = run(reg, 1, t)
    h.mem = {**TIGHT, "full": 30.0}
    run(reg, 5, t)
    assert h.did("freeze") == []


def test_one_forced_pause_at_a_time_and_two_minutes_at_most():
    h = judged({"b.scope": 1, "c.scope": 1}, {**TIGHT, "ram": .01})
    log = []
    reg = pr.Regulator(h, log.append)
    run(reg, 24)
    assert h.did("freeze") == ["b.scope"] and h.did("thaw") == []
    run(reg, 1, 1000.0 + pr.PAUSE_MAX_S)
    assert h.did("thaw") == ["b.scope"] and h.did("freeze") == ["b.scope", "c.scope"]
    assert [e["forced"] for e in log if e["kind"] == "pause"] == [True, True]


def test_forbidden_is_never_paused_whatever_the_memory():
    h = judged({}, {"full": 90.0, "ram": .001, "swap": 0.0})
    run(pr.Regulator(h), 60)
    assert h.asked and h.did("freeze") == []


def test_the_groups_of_the_other_tool_are_left_alone():
    h = judged({"b.scope": 0, "c.scope": 0}, theirs=["b.scope"])
    reg = pr.Regulator(h, frozen={"b.scope": 0.0})       # both of us hold it
    reg.step(1000.0)
    assert h.did("freeze") == ["c.scope"] and h.did("thaw") == [] and "b.scope" not in h.asked
    h.mem = OK
    t = run(reg, 12, 1005.0)
    assert h.did("thaw") == ["c.scope"]
    h.held_by_peer = set()                               # their time is up and nobody resumed it
    run(reg, 1, t)
    assert h.did("thaw") == ["c.scope", "b.scope"]


def test_stopping_resumes_all_we_paused_even_if_the_other_tool_holds_it():
    h = judged({}, OK, theirs=["b.scope"])
    pr.Regulator(h, frozen={"b.scope": 1.0}).resume_all(2.0, "stopped")
    assert h.did("thaw") == ["b.scope"]


def test_a_group_that_ends_while_paused_is_written_down():
    h, log = judged({"b.scope": 0}), []
    reg = pr.Regulator(h, log.append)
    reg.step(1000.0)
    for p in [p for p, v in h.procs.items() if v["cg"].endswith("b.scope")]:
        del h.procs[p]
    reg.step(1005.0)
    assert [e["unit"] for e in log if e["kind"] == "gone"] == ["b.scope"] and not reg.frozen


def test_the_log_names_the_program_and_never_its_arguments():
    h, log = two(), []
    h.procs[21]["cmd"] = "python --password hunter2"
    pr.Regulator(h, log.append).step(1000.0)
    e = next(e for e in log if e["kind"] == "pause")
    assert e["name"] == "python" and "hunter2" not in str(log)


@pytest.mark.skipif(not __import__("sys").platform.startswith("linux"), reason="Linux")
def test_the_real_judge(tmp_path, monkeypatch):
    monkeypatch.setattr(pr, "JUDGE_S", 0.5)
    j = tmp_path / "judge"
    j.write_text("""#!/bin/sh
[ "$1" = pausable ] || exit 9
case $2 in
  yes) echo declare; echo more; exit 0;;
  no) echo non-declare; exit 10;;
  never) echo interdit; exit 2;;
  crash) echo Traceback >&2; exit 1;;
  crash-late) echo non-declare; exit 1;;
  mute) exit 0;;
  other) echo ok; exit 0;;
  mixed) echo non-declare; exit 0;;
  mixed2) echo declare; exit 10;;
  second) echo; echo declare; exit 0;;
  odd) printf '\\377declare'; exit 0;;
  slow) exec sleep 5;;
esac
""")
    j.chmod(0o755)
    h = pr.Host(judge=str(j))
    got = {u: h.verdict(u) for u in ("yes", "no", "never", "crash", "crash-late", "mute", "other", "mixed", "mixed2", "second",
                                     "odd", "slow")}
    assert got.pop("yes") == 0 and got.pop("no") == 1 and got.pop("slow") is None
    assert set(got.values()) == {2}, got
    assert pr.Host(judge=str(tmp_path / "absent")).verdict("yes") is None


@pytest.mark.parametrize("text, expected", [
    ('{"ecrit_a": 1, "en_pause": [{"groupe": "x.scope", "depuis": 1, "jusqu_a": 200}, {"groupe": "y.scope", "jusqu_a": 50}]}', {"x.scope"}),
    ("", set()), ("{", set()), ("[]", set()), ('{"en_pause": null}', set()), ('{"en_pause": ["x"]}', set())])
def test_the_state_of_the_other_tool(tmp_path, text, expected):
    (tmp_path / "s.json").write_text(text)
    assert pr.Host(root=str(tmp_path), peer="/s.json").theirs(100) == expected


BUILDING = {"full": 5.0, "ram": .3, "swap": .5}


@pytest.mark.parametrize("mem, asked", [(OK, False), ({**BUILDING, "full": 4.9}, False), (BUILDING, True), ({**OK, "ram": .09}, True)])
def test_the_judge_is_asked_while_memory_gets_short_not_before(mem, asked):
    h = judged({"b.scope": 0}, mem)
    pr.Regulator(h).step(1000.0)
    assert bool(h.asked) is asked and h.did("freeze") == []


def silent_after(verdict, wait, mem):
    """The judge answers once while pressure builds, then never again; the stall comes ``wait`` seconds later."""
    h = judged({"b.scope": verdict}, BUILDING, units=("b.scope",))
    reg = pr.Regulator(h)
    reg.step(1000.0)
    h.verdict = lambda u: None
    h.mem = mem
    reg.step(1000.0 + wait)
    return h.did("freeze")


END = {"full": 15.0, "ram": .02, "swap": .1}


@pytest.mark.parametrize("verdict, wait, mem, paused", [
    (0, 9, TIGHT, True), (0, 10, TIGHT, False), (0, 29, END, True), (0, 30, END, False),
    (1, 9, TIGHT, False), (1, 29, END, True), (1, 30, END, False), (2, 9, END, False), (2, 29, END, False), (2, 40, END, False)])
def test_an_old_answer_serves_only_so_long(verdict, wait, mem, paused):
    assert bool(silent_after(verdict, wait, mem)) is paused


def test_a_new_no_replaces_an_older_yes():
    h = judged({"b.scope": 0}, BUILDING, units=("b.scope",))
    reg = pr.Regulator(h)
    reg.step(1000.0)
    h.verdict = lambda u: 2
    h.mem = END
    reg.step(1005.0)
    assert h.did("freeze") == []


def test_a_judge_that_never_answers_pauses_nothing_and_is_asked_once_per_group_and_step():
    h = judged({}, END)
    h.verdict = lambda u: h.asked.append(u)
    run(pr.Regulator(h), 10)
    assert h.did("freeze") == [] and len(h.asked) == 20


def test_without_a_judge_nobody_is_asked():
    h = two()
    h.verdict = lambda u: pytest.fail("asked")
    pr.Regulator(h).step(1000.0)
    assert h.did("freeze") == ["b.scope"]


def test_almost_no_memory_is_enough_even_with_free_swap_and_no_stall_yet():
    h = judged({"b.scope": 1}, {"full": 0.0, "ram": .029, "swap": .9}, units=("b.scope",))
    run(pr.Regulator(h), 10)
    assert h.did("freeze") == ["b.scope"] and h.did("thaw") == []
    h = two(mem={"full": 0.0, "ram": .029, "swap": .9})          # no judge: as before
    pr.Regulator(h).step(1000.0)
    assert h.did("freeze") == []


def test_a_group_someone_else_froze_is_neither_paused_nor_resumed():
    for judge in (True, False):
        h = judged({"b.scope": 0, "c.scope": 0})
        if not judge:
            h.judge = h.peer = ""
        h.paused = lambda u: u == "b.scope"              # and nothing readable says whose it is
        reg = pr.Regulator(h)
        t = run(reg, 3)
        h.mem = OK
        run(reg, 12, t)
        assert h.did("freeze") == ["c.scope"] and h.did("thaw") == ["c.scope"] and "b.scope" not in h.asked


def test_a_group_frozen_by_another_while_the_judge_answers_is_left_to_them():
    h = judged({}, END, units=("b.scope",))
    seen = []
    h.paused = lambda u: bool(seen)
    h.verdict = lambda u: seen.append(u) or 1
    reg = pr.Regulator(h)
    reg.step(1000.0)
    assert seen and h.did("freeze") == [] and not reg.frozen and not reg.forced


def test_our_own_pause_is_still_ours():
    h = judged({"b.scope": 0}, units=("b.scope",))
    h.paused = lambda u: "b.scope" in h.did("freeze")
    reg = pr.Regulator(h)
    t = run(reg, 2)
    h.mem = OK
    run(reg, 4, t)
    assert h.did("freeze") == h.did("thaw") == ["b.scope"]


def test_a_clock_that_goes_back_ends_the_pause_at_once():
    h, log = two(), []
    reg = pr.Regulator(h, log.append)
    reg.step(100000.0)
    reg.step(5000.0)
    assert h.did("thaw") == ["b.scope"] and [e["why"] for e in log if e["kind"] == "resume"] == ["the clock went back"]
    run(reg, 23, 5005.0)
    assert h.did("freeze") == ["b.scope"]                # rests its two minutes, counted on the new clock
    run(reg, 3, 5000.0 + pr.COOLDOWN_S)
    assert h.did("freeze") == ["b.scope"] * 2


def test_a_pause_of_the_future_found_at_start_ends_too():
    h = two(mem=OK)
    pr.Regulator(h, frozen={"b.scope": 9e9}).step(1000.0)
    assert h.did("thaw") == ["b.scope"]


def test_answers_and_the_long_stall_do_not_survive_a_clock_that_goes_back():
    h = judged({"b.scope": 1}, {**TIGHT, "full": 30.0}, units=("b.scope",))
    reg = pr.Regulator(h)
    run(reg, 5, 100000.0)
    h.verdict = lambda u: None
    h.mem = END
    reg.step(99990.0)
    assert not reg.known and h.did("freeze") == []
    reg.known["b.scope"] = (1, 1e9)                      # whatever left it there
    reg.step(99995.0)
    assert h.did("freeze") == []


def test_a_claim_of_the_future_is_worth_nothing(tmp_path):
    (tmp_path / "s.json").write_text(
        '{"en_pause": [{"groupe": "old.scope", "depuis": 9000, "jusqu_a": 9120}, {"groupe": "now.scope", "depuis": 102, "jusqu_a": 220}]}')
    assert pr.Host(root=str(tmp_path), peer="/s.json").theirs(100) == {"now.scope"}


@kernel_files
def test_the_real_file_says_who_is_frozen(tmp_path):
    h = pr.Host(root=str(tmp_path))
    d = tmp_path / h.group("x.scope").removeprefix(str(tmp_path)).lstrip("/")
    d.mkdir(parents=True)
    f = d / "cgroup.freeze"
    f.write_text("0\n")
    assert not h.paused("x.scope") and not h.paused("absent.scope")
    f.write_text("1\n")
    assert h.paused("x.scope")
