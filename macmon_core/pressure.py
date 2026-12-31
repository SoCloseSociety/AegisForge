"""The pressure regulator: keeps a crowded workstation usable.

The guard (guard.py) looks once a minute at ONE runaway process of a short
allow-list. A desktop that freezes because forty legitimate jobs run at once
needs something else: quick, and about GROUPS of processes. `aegis pressure
--watch` runs as the user, every few seconds:

  1. DEMOTE. A heavy process tree started by a coding agent (or already at
     nice >= 10) is moved, running, into a low-weight systemd slice. It keeps
     every idle core and gives way as soon as the desktop wants one.
  2. PAUSE. When the machine stalls on memory, the biggest group of that slice
     is frozen (cgroup freezer), one per step, those that work before those
     that do nothing. The oldest group is never
     frozen, so work always goes on. A pause ends when memory is back, after
     ``PAUSE_MAX_S`` at the latest, and whenever the regulator stops.
  3. CLEAN UP AND TELL. When memory gets short it starts the machine's own
     clean-up unit (``--relief``, at most every ``RELIEF_S``), and says what it
     did in a notification; a stall that lasts is a critical one.
  4. LAST RESORT IS THE KERNEL'S. Demoted work gets a high ``oom_score_adj``:
     if memory really runs out, a batch job goes, not the desktop.

  5. FREE A FROZEN APP. A crash reporter (crashpad) that never lets go of the
     dead process it was describing blocks the whole application: every window
     of the editor hangs. After ``STUCK_TICKS`` that reporter is ended, and the
     application starts again where it was.

WITH A JUDGE. Where another tool of the machine already decides what may wait,
``--judge PROGRAM`` makes this one the safety net. ``PROGRAM pausable UNIT`` is
asked before every pause, and answers with an exit code AND a first line that
agree: 0 ``declare`` = able to wait, paused as above; 10 ``non-declare`` = nobody
said so, only when the machine is about to stop (``DIRE_*``), one group at a
time; anything else = never. So a judge that crashes (code 1) or another program
of the same name forbids, it never allows. The
question is put as soon as memory gets short, and an answer serves ``FRESH_S``:
when everything stalls it may be too late to start a program. As a last resort
an answer of less than ``STALE_S`` still counts.
``--peer FILE`` is that tool's state: a group listed in its ``en_pause`` belongs
to it until ``jusqu_a``, even if the tool is gone since.

That is Linux. macOS and Windows have the same rules with other hands
(pressure_host.py): 1 lowers the priority, 2 suspends the group's processes, 3
only tells, 4 and 5 stay the system's.

It NEVER kills anything else. It never moves or freezes a tree holding a window the user
opened, an agent session or an MCP server, and never freezes a git, ssh, copy,
package or database operation.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
from pathlib import Path

from .utils import MACMON_DIR

SLICE = "aegisbatch.slice"
WEIGHT = 10
TICK_S = 5.0
SUSTAIN = 3               # ticks a tree must stay heavy before it is moved
HOT_CORES = 0.7
IDLE_CORES = 0.01         # a group under this does nothing: an idle build server ticks at 0.002
BIG_RSS = 1.5e9
FULL_HIGH, FULL_LOW = 10.0, 3.0     # % of the last 10 s every task waited for memory
FREE_MIN = 0.05                     # RAM available AND swap free under this share: pause as well
FREE_OK = 0.10
CALM_TICKS = 3
PAUSE_MAX_S = 120
COOLDOWN_S = 120                    # a resumed group runs at least this long
DIRE_RAM = 0.03                     # with a judge, what it takes to pause undeclared work: this little RAM...
DIRE_FULL, DIRE_S = 25.0, 30        # ...or everything waiting for memory this much, for this long
JUDGE_S = 2.0
SYSTEMD_S = 3.0                     # systemd answers late on a stalled machine: the step must go on without it
ANSWERS = {(0, "declare"): 0, (10, "non-declare"): 1}
ASK_FULL, ASK_RAM = 5.0, 0.10       # from here the questions are put, before any pause is needed
FRESH_S, STALE_S = 10, 30
JUDGE_MAX = 4                       # groups asked about per step: a step must stay short
CLOCK_S = 60                        # two programs reading the same clock may differ by a slow step, not more
RECHECK = 6                         # steps a process's command and group are kept before they are read again
OOM_ADJ = 600
STRAIN = 5.0                        # stall share from which the clean-up starts, before any pause
RELIEF_S = 600
NOTICE_S = 900                      # the same notice at most every 15 minutes
LONG_STALL_S = 60
STUCK_TICKS = 6                     # a dead process held this long by a crash reporter is a hang, not a report

AGENTS = {"claude", "codex"}
WINDOWS = {"code", "chrome", "chromium", "firefox", "firefox-esr", "brave", "cursor"}
NO_PAUSE = {"git", "rsync", "scp", "sftp", "ssh", "docker", "docker-compose", "apt", "apt-get", "dpkg", "pip", "pip3",
            "npm", "pnpm", "yarn", "uv", "adb", "pg_dump", "pg_restore", "psql", "postgres", "mysqld", "redis-server",
            "systemctl", "mv", "cp", "tar", "restic", "rclone", "alembic"}

REPORTERS = {"chrome_crashpad_handler", "crashpad_handler"}

STATE = MACMON_DIR / "pressure.json"
LOG = MACMON_DIR / "pressure.jsonl"


class Host:
    """Everything that touches the machine. Tests pass a fake."""

    near = True                         # until memory() says otherwise
    dead: list[int] | None = None       # the dead processes the last sweep met; None before the first

    def __init__(self, slice_: str = SLICE, root: str = "/", relief: str = "", judge: str = "", peer: str = ""):
        self.slice, self.root, self.uid, self.relief_unit = slice_, root, getattr(os, "getuid", int)(), relief
        self.judge, self.peer = judge, peer
        self.kept: dict[int, tuple] = {}    # {pid: (start, short name), cmd, cg}: a step must cost next to nothing
        self.sweep = 0

    def verdict(self, unit: str) -> int | None:
        """0 = may wait, 1 = nobody said so, 2 = never; None = no answer."""
        try:
            r = subprocess.run([self.judge, "pausable", unit], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, timeout=JUDGE_S)
        except (OSError, subprocess.SubprocessError):
            return None
        word = r.stdout.partition(b"\n")[0].decode("ascii", "replace").strip()
        return ANSWERS.get((r.returncode, word), 2)

    def theirs(self, now: float) -> set[str]:
        """The groups the other tool holds right now."""
        try:
            rows = json.loads(self.read(self.peer))["en_pause"] if self.peer else []
            # held since a date still to come: written before the clock went back, worth nothing
            return {str(g["groupe"]) for g in rows
                    if float(g["jusqu_a"]) > now and float(g.get("depuis") or 0) <= now + CLOCK_S}
        except (ValueError, KeyError, TypeError, AttributeError):
            return set()

    def read(self, path: str) -> str:
        # os.read, not open(): thousands of these small files are read every minute
        try:
            fd = os.open(os.path.join(self.root, path.lstrip("/")), os.O_RDONLY)
        except OSError:
            return ""
        try:
            parts = []
            while part := os.read(fd, 65536):
                parts.append(part)
            return b"".join(parts).decode("utf-8", "replace")
        except OSError:
            return ""
        finally:
            os.close(fd)

    def memory(self) -> dict:
        """{"full": PSI avg10, "ram": available share, "swap": free share (1.0 without swap)}."""
        m = re.search(r"^full avg10=([\d.]+)", self.read("/proc/pressure/memory"), re.M)
        i = {k: int(v) for k, v in re.findall(r"^(\w+):\s+(\d+)", self.read("/proc/meminfo"), re.M)}
        out = {"full": float(m[1]) if m else 0.0,
               "ram": i.get("MemAvailable", 1) / max(1, i.get("MemTotal", 1)),
               "swap": i.get("SwapFree", 0) / i["SwapTotal"] if i.get("SwapTotal") else 1.0}
        # a pause may be near: the next sweep must read everything, nothing remembered is good enough
        self.near = out["full"] >= ASK_FULL or out["ram"] < ASK_RAM
        return out

    def processes(self) -> dict[int, dict]:
        """This user's processes: {pid: ppid, name, cmd, nice, ticks, rss, start, cg}."""
        out, page = {}, os.sysconf("SC_PAGE_SIZE")
        self.sweep, before, self.kept, self.dead = self.sweep + 1, self.kept, {}, []
        proc = os.path.join(self.root, "proc")
        for d in os.listdir(proc):
            if not d.isdigit():
                continue
            try:
                if os.stat(f"{proc}/{d}").st_uid != self.uid:
                    continue
            except OSError:
                continue
            head, _, tail = self.read(f"/proc/{d}/stat").rpartition(")")
            st, pid = tail.split(), int(d)
            if st[:1] == ["Z"]:
                self.dead.append(pid)
            if len(st) < 22 or st[0] in "ZX":
                continue
            who = (st[19], head)                # a new program in the same process has another short name
            old = before.get(pid)
            if self.near or not old or old[0] != who or (self.sweep + pid) % RECHECK == 0:
                old = (who, self.read(f"/proc/{d}/cmdline").replace("\0", " ").strip(),
                       self.read(f"/proc/{d}/cgroup").strip().rpartition("::")[2])
            self.kept[pid] = old
            cmd = old[1]
            out[pid] = {"ppid": int(st[1]), "cmd": cmd, "name": program(cmd),
                        "nice": int(st[16]), "ticks": int(st[11]) + int(st[12]), "rss": int(st[21]) * page,
                        "start": int(st[19]), "cg": old[2]}
        return out

    def held_dead(self) -> list[tuple[int, int]]:
        """(dead process, crash reporter holding it) for this user."""
        out = []
        for d in os.listdir(os.path.join(self.root, "proc")) if self.dead is None else map(str, self.dead):
            if not d.isdigit() or self.read(f"/proc/{d}/stat").rpartition(")")[2].split()[:1] != ["Z"]:
                continue
            m = re.search(r"^TracerPid:\s+(\d+)", self.read(f"/proc/{d}/status"), re.M)
            tracer = int(m[1]) if m else 0
            exe = self.read(f"/proc/{tracer}/cmdline").split("\0")[0] if tracer else ""
            if os.path.basename(exe) in REPORTERS and os.stat(os.path.join(self.root, f"proc/{tracer}")).st_uid == self.uid:
                out.append((int(d), tracer))
        return out

    def end(self, pid: int):
        import signal
        os.kill(pid, signal.SIGTERM)

    def _run(self, *argv) -> bool:
        """True when it succeeded in time. A slow or missing program is a no, never an exception."""
        try:
            return subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, timeout=SYSTEMD_S).returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False

    def _systemctl(self, *a) -> bool:
        return self._run("systemctl", "--user", *a)

    def prepare(self):
        self._systemctl("start", self.slice)
        self._systemctl("set-property", "--runtime", self.slice, f"CPUWeight={WEIGHT}")

    def demote(self, pids: list[int], label: str) -> str | None:
        """Move running processes into a new scope of the slice (systemd does the move)."""
        unit = f"aegis-{label}.scope"
        for p in pids:
            self.kept.pop(p, None)              # their group is about to change
        argv = ["busctl", "--user", "call", "org.freedesktop.systemd1", "/org/freedesktop/systemd1",
                "org.freedesktop.systemd1.Manager", "StartTransientUnit", "ssa(sv)a(sa(sv))", unit, "fail",
                "4", "Slice", "s", self.slice, "PIDs", "au", str(len(pids)), *map(str, pids),
                "CPUWeight", "t", str(WEIGHT), "CollectMode", "s", "inactive-or-failed", "0"]
        return unit if self._run(*argv) else None

    def group(self, unit: str) -> str:
        """The unit's cgroup folder. A dash in a slice name nests: a-b.slice lives in a.slice."""
        parts = self.slice.removesuffix(".slice").split("-")
        nest = ["-".join(parts[:i + 1]) + ".slice" for i in range(len(parts))]
        return os.path.join(self.root, f"sys/fs/cgroup/user.slice/user-{self.uid}.slice/user@{self.uid}.service", *nest, unit)

    def _freezer(self, unit: str, value: str) -> bool:
        # The kernel's own file: `systemctl --user freeze` is refused in some sessions, seen on a real machine.
        try:
            with open(os.path.join(self.group(unit), "cgroup.freeze"), "r+", encoding="utf-8") as fh:
                fh.write(value)
            return True
        except OSError:
            return False

    def freeze(self, unit: str) -> bool:
        return self._freezer(unit, "1")

    def paused(self, unit: str) -> bool:
        """Is the group frozen already, by anyone?"""
        try:
            with open(os.path.join(self.group(unit), "cgroup.freeze"), encoding="utf-8") as fh:
                return fh.read().strip() == "1"
        except OSError:
            return False

    def thaw(self, unit: str) -> bool:
        """True when the group runs again, or no longer exists."""
        return self._freezer(unit, "0") or not os.path.exists(self.group(unit))

    def relief(self) -> bool:
        """Start the machine's clean-up unit, without waiting for it."""
        return bool(self.relief_unit) and self._systemctl("start", "--no-block", self.relief_unit)

    def notify(self, msg: str, urgency: str):
        from . import sentinel
        sentinel._notify(f"{sentinel.ALERT_TITLE} pressure", msg, urgency)

    def expendable(self, pid: int):
        """Raising the score needs no privilege. Never lowers one."""
        try:
            path = os.path.join(self.root, f"proc/{pid}/oom_score_adj")
            with open(path, encoding="utf-8") as fh:
                if int(fh.read()) >= OOM_ADJ:
                    return
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(str(OOM_ADJ))
        except (OSError, ValueError):
            pass


def program(cmd: str) -> str:
    """The program's name. An AI session has several: ``claude``, ``claude.exe`` (npm, on Linux too), ``node .../claude-code/cli.js``."""
    first, _, rest = cmd.partition(" ")
    n = os.path.basename(first).lstrip("-").removesuffix(".exe")
    return "claude" if n in ("node", "bun") and "/@anthropic-ai/claude-code/" in rest.partition(" ")[0] else n


def unit_of(cg: str) -> str:
    return cg.rpartition("/")[2]


def tree(root: int, kids: dict[int, list[int]]) -> list[int]:
    out, todo = [], [root]
    while todo:
        p = todo.pop()
        out.append(p)
        todo += kids.get(p, [])
    return out


def _window(p: dict) -> bool:
    return p["name"] in WINDOWS and "--headless" not in p["cmd"] and "--type=" not in p["cmd"]


def movable(pids: list[int], procs: dict[int, dict]) -> bool:
    """No agent session, no MCP server, no window of the user in this tree."""
    return not any(procs[p]["name"] in AGENTS or "mcp" in procs[p]["cmd"].lower() or _window(procs[p]) for p in pids)


def roots(procs: dict[int, dict], slice_: str) -> list[int]:
    """Tops of the trees that may be moved: what an agent started, or work already at nice >= 10."""
    out = []
    for pid, p in procs.items():
        if f"/{slice_}/" in p["cg"] or not unit_of(p["cg"]).endswith(".scope") or p["name"] in AGENTS:
            continue
        up = procs.get(p["ppid"])
        if up and up["name"] in AGENTS:
            out.append(pid)
        elif p["nice"] >= 10 and not (up and up["nice"] >= 10):
            a, seen = up, 0
            while a and a["name"] not in AGENTS and seen < 64:     # under an agent: its own root covers it
                a, seen = procs.get(a["ppid"]), seen + 1
            if not a:
                out.append(pid)
    return out


class Regulator:
    def __init__(self, host, log=lambda e: None, save=lambda frozen: None, frozen: dict | None = None):
        self.h, self.log, self.save = host, log, save
        self.prev: dict = {}
        self.streak: dict = {}
        self.first: dict[str, float] = {}
        self.frozen: dict[str, float] = dict(frozen or {})
        self.thawed: dict[str, float] = {}
        self.calm = 0
        self.last = None
        self.since = None                   # start of the current stall
        self.sent: dict[str, float] = {}
        self.held: dict[tuple[int, int], int] = {}
        self.dire = None                    # start of the stretch above DIRE_FULL
        self.known: dict[str, tuple[int, float]] = {}       # the last answer of the judge, and when
        self.forced: set[str] = set()       # paused as a last resort, against no declaration

    def _say(self, kind, now, **kw):
        self.log({"ts": int(now), "kind": kind, **kw})

    def _due(self, key: str, every: float, now: float) -> bool:
        if now - self.sent.get(key, -1e9) < every:
            return False
        self.sent[key] = now
        return True

    def _tell(self, key: str, msg: str, urgency: str, now: float):
        if self._due(key, NOTICE_S, now):
            try:
                self.h.notify(msg, urgency)
            except Exception as e:          # a notice must never stop the regulator
                self._say("error", now, why=f"notice: {e!r}"[:200])

    def resume(self, unit: str, now: float, why: str):
        if not self.h.thaw(unit):           # keep the record: the next step tries again
            self._say("error", now, unit=unit, why="could not resume")
            return
        self.frozen.pop(unit, None)
        self.thawed[unit] = now
        self.save(self.frozen)
        self._say("resume", now, unit=unit, why=why)

    def resume_all(self, now: float, why: str):
        for u in list(self.frozen):
            self.resume(u, now, why)

    def _ask(self, can: list[str], weight, now: float):
        """Put the question for the biggest groups, before the answers are too old to serve at the next step."""
        for u in sorted(can, key=weight, reverse=True)[:JUDGE_MAX]:
            if u in self.known and 0 <= now - self.known[u][1] < FRESH_S - TICK_S:
                continue
            v = self.h.verdict(u)
            if v is not None:               # no answer: the last one keeps ageing
                self.known[u] = (v, now)

    def _choose(self, can: list[str], weight, m: dict, now: float) -> str | None:
        """The group to pause: the biggest, or with a judge the biggest it allows."""
        can = sorted(can, key=weight, reverse=True)
        if not getattr(self.h, "judge", ""):
            return can[0] if can else None
        last = m["ram"] < DIRE_RAM or (self.dire is not None and now - self.dire >= DIRE_S)
        said = {}
        for u in can[:JUDGE_MAX]:
            v, at = self.known.get(u, (None, 0))
            if v is not None and 0 <= now - at < (STALE_S if last else FRESH_S):
                said.setdefault(v, u)
        if 0 in said:
            return said[0]
        spare = said.get(1)
        if spare is None or not last or self.forced & set(self.frozen):
            return None
        self.forced.add(spare)
        return spare

    def unstick(self, now: float):
        self.held = {k: self.held.get(k, 0) + 1 for k in self.h.held_dead()}
        for (dead, reporter), n in self.held.items():
            if n >= STUCK_TICKS:
                self.held[dead, reporter] = 0
                self.h.end(reporter)
                self._say("unstick", now, dead=dead, reporter=reporter)
                self._tell("unstick", "Freed a frozen application", "normal", now)

    def _clock_went_back(self, now: float):
        """Every date kept so far is in the future: none may hold a pause, a rest or a notice."""
        self.known.clear()
        self.dire = self.since = None
        for kept in (self.thawed, self.sent):
            for k, t in kept.items():
                kept[k] = min(t, now)

    def _others(self, unit: str) -> bool:
        """Frozen, and not by us: whoever did it resumes it."""
        seen = getattr(self.h, "paused", None)
        return bool(seen) and unit not in self.frozen and seen(unit)

    def step(self, now: float, hz: int = 100):
        if self.last and now < self.last:
            self._clock_went_back(now)
        try:
            self.unstick(now)
        except OSError as e:
            self._say("error", now, why=f"unstick: {e!r}"[:200])
        m = self.h.memory()                 # one reading for the step: it says how to sweep AND whether to pause
        procs = self.h.processes()
        dt = now - self.last if self.last else 0
        self.last = now
        cores = {pid: (p["ticks"] - self.prev[pid, p["start"]]) / hz / dt
                 for pid, p in procs.items() if dt > 0 and (pid, p["start"]) in self.prev}
        self.prev = {(pid, p["start"]): p["ticks"] for pid, p in procs.items()}
        kids: dict[int, list[int]] = {}
        for pid, p in procs.items():
            kids.setdefault(p["ppid"], []).append(pid)

        # 1. demote
        streak, refused = {}, False
        for r in roots(procs, self.h.slice):
            t = [p for p in tree(r, kids) if f"/{self.h.slice}/" not in procs[p]["cg"]]
            use, rss = sum(cores.get(p, 0) for p in t), sum(procs[p]["rss"] for p in t)
            if (use < HOT_CORES and rss < BIG_RSS) or not movable(t, procs):
                continue
            key = (r, procs[r]["start"])
            streak[key] = self.streak.get(key, 0) + 1
            if streak[key] >= SUSTAIN and not refused:      # after a refusal the others wait: a pause may be urgent
                unit = self.h.demote(t, f"{r}-{procs[r]['start']}")
                if not unit:
                    streak[key], refused = 0, True      # a process ended, or systemd is slow: try again later
                self._say("demote" if unit else "error", now, unit=unit, pid=r, name=procs[r]["name"], n=len(t),
                          cores=round(use, 1), rss_mb=int(rss / 1e6))
        self.streak = streak

        # 2. what lives in the slice
        units: dict[str, list[int]] = {}
        for pid, p in procs.items():
            if f"/{self.h.slice}/" in p["cg"]:
                units.setdefault(unit_of(p["cg"]), []).append(pid)
                if p["name"] not in AGENTS:         # an AI session is never the first to go
                    self.h.expendable(pid)
        self.first = {u: self.first.get(u, min(procs[p]["start"] for p in ps)) for u, ps in units.items()}
        self.thawed = {u: t for u, t in self.thawed.items() if u in units}
        for u in [u for u in self.frozen if u not in units]:
            self.frozen.pop(u)
            self.save(self.frozen)
            self._say("gone", now, unit=u, why="ended while paused")
        self.forced &= set(self.frozen)

        # 3. pause / resume
        short = m["ram"] < FREE_MIN and m["swap"] < FREE_MIN
        judge = getattr(self.h, "judge", "")
        out = bool(judge) and m["ram"] < DIRE_RAM       # agreed with the judge: enough by itself, whatever the swap
        stalled = m["full"] >= FULL_HIGH or short or out
        self.calm = self.calm + 1 if m["full"] <= FULL_LOW and not out and (m["ram"] >= FREE_OK or m["swap"] >= FREE_OK) else 0
        self.since = (self.since or now) if stalled else None
        self.dire = (self.dire or now) if m["full"] >= DIRE_FULL else None
        theirs = self.h.theirs(now) if getattr(self.h, "peer", "") else set()
        for u, t in list(self.frozen.items()):
            if now < t:                         # a pause of the future would never end
                self.resume(u, now, "the clock went back")
            elif now - t >= PAUSE_MAX_S and u not in theirs:    # theirs too: they resume it, or we do when their time is up
                self.resume(u, now, "time limit")
        self.known = {u: k for u, k in self.known.items() if u in units}
        if stalled or (judge and (m["full"] >= ASK_FULL or m["ram"] < ASK_RAM)):
            running = sorted((u for u in units if u not in self.frozen), key=self.first.get)
            can = [u for u in running[1:] if u not in theirs and now - self.thawed.get(u, -1e9) >= COOLDOWN_S
                   and not any(procs[p]["name"] in NO_PAUSE for p in units[u]) and movable(units[u], procs)
                   and not self._others(u)]

            def weight(u):
                return sum(procs[p]["rss"] for p in units[u])

            def rank(u):        # pausing a group that does nothing relieves nothing, however big: it comes last
                return sum(cores.get(p, 0) for p in units[u]) >= IDLE_CORES, weight(u)
            if judge:
                self._ask(can, rank, now)
        if stalled:
            u = self._choose(can, rank, m, now)
            if u and self._others(u):           # frozen by someone else while the judge was answering
                self.forced.discard(u)
                u = None
            if u:
                self.frozen[u] = now
                self.save(self.frozen)          # recorded BEFORE the freeze: a crash still ends in a resume
                if self.h.freeze(u):
                    self._say("pause", now, unit=u, full=m["full"], ram=round(m["ram"], 3), swap=round(m["swap"], 3),
                              rss_mb=int(weight(u) / 1e6), forced=u in self.forced,
                              # the program alone: its arguments may hold a secret
                              name=procs[max(units[u], key=lambda p: procs[p]["rss"])]["name"][:40])
                    self._tell("pause", "Paused background work, memory was stalling", "normal", now)
                else:
                    self.resume(u, now, "could not pause")
            if now - self.since >= LONG_STALL_S:
                self._tell("long", "Memory still stalling after the pauses", "critical", now)
        elif self.calm >= CALM_TICKS and set(self.frozen) - theirs:
            self.resume(min(set(self.frozen) - theirs, key=self.frozen.get), now, "memory is back")
            self.calm = 0
        # last: it may take seconds, and the pause must not wait for it
        if (stalled or m["full"] >= STRAIN) and self._due("relief", RELIEF_S, now) and self.h.relief():
            self._say("relief", now, full=m["full"], ram=round(m["ram"], 3), swap=round(m["swap"], 3))


# ── the command ──────────────────────────────────────────────────────────

def _load() -> dict[str, float]:
    try:
        return {str(k): float(v) for k, v in json.loads(STATE.read_text()).items()}
    except (OSError, ValueError, AttributeError, TypeError):
        return {}


def _save(frozen: dict):
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(frozen))
    os.replace(tmp, STATE)


def _log(e: dict):
    line = json.dumps(e, ensure_ascii=False)
    print(line, flush=True)
    try:
        if LOG.exists() and LOG.stat().st_size > 2_000_000:
            os.replace(LOG, LOG.with_suffix(".old"))
        with open(LOG, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass


def run_pressure(watch=False, undo=False, slice_=SLICE, relief="", install=None, judge="", peer="") -> int:
    import signal
    import sys
    linux = sys.platform.startswith("linux")
    if linux and not Path("/proc/pressure/memory").exists():
        print("The pressure regulator needs a Linux kernel with pressure information (PSI).")
        return 1
    MACMON_DIR.mkdir(parents=True, exist_ok=True)
    if install is not None:
        from .pressure_host import autostart
        ok, why = autostart(install)
        print(why if not ok else "Started, now and at every login." if install else "Stopped and removed.")
        if install or not ok:
            return 0 if ok else 1
        undo = True
    if linux:
        host = Host(slice_, relief=relief, judge=judge, peer=peer)
    else:
        from .pressure_host import PortableHost
        host = PortableHost(slice_)
    reg = Regulator(host, _log, _save, _load())
    if undo or watch:
        reg.resume_all(time.time(), "asked" if undo else "restart")     # a previous run may have left a pause
    if undo:
        return 1 if reg.frozen else 0
    if not watch:
        print(json.dumps({"slice": slice_, "memory": reg.h.memory(), "paused": sorted(reg.frozen)}))
        try:
            print("\n".join(LOG.read_text(encoding="utf-8").splitlines()[-15:]))
        except OSError:
            print("No action yet.")
        return 0

    def stop(*_):
        raise SystemExit(0)
    signal.signal(signal.SIGTERM, stop)
    reg.h.prepare()
    hz = getattr(host, "hz", 0) or os.sysconf("SC_CLK_TCK")
    try:
        while True:
            try:
                reg.step(time.time(), hz)
            except Exception as e:      # one bad reading must not leave the machine without a regulator
                _log({"ts": int(time.time()), "kind": "error", "why": repr(e)[:200]})
            time.sleep(TICK_S)
    finally:
        reg.resume_all(time.time(), "regulator stopped")
