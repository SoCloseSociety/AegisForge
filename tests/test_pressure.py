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
