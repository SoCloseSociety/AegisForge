"""Gives memory back by itself: closes the build servers nobody uses any more.

`aegis memory` says what looks forgotten; this acts on the one kind that is
always safe to close. A Gradle or Kotlin build leaves a server running for hours
in case another build comes. It holds gigabytes, keeps nothing of the user's,
and the next build starts a new one by itself in a few seconds.

One is closed only when ALL of this holds:
  - its own command line says what it is (a Java program with exactly that main
    class): never a guess from a name;
  - nobody is connected to it, now and again right before it is closed;
  - it did nothing for ``IDLE_S`` (``SHORT_IDLE_S`` when memory is short),
    measured from one pass to the next; time spent paused does not count;
  - it is this user's, started nothing but other build servers, and does not
    carry FIN_DE_TRAVAIL=garder.

It is asked to stop (SIGTERM), never forced. An editor, a terminal, an AI
session, a browser, an emulator or a database is never looked at.

`aegis relief --install` runs a pass every two minutes (a systemd user timer on Linux, a scheduled task on Windows).
"""
from __future__ import annotations

import json
import os
import re
import sys
import time

import psutil

from .utils import MACMON_DIR, format_size

GONE = (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, OSError)
SERVERS = {"org.gradle.launcher.daemon.bootstrap.GradleDaemon": "Gradle",
           "org.jetbrains.kotlin.daemon.KotlinCompileDaemon": "Kotlin"}
WORKER = "worker.org.gradle.process.internal.worker.GradleWorkerMain"     # goes with its Gradle
KEEP = "FIN_DE_TRAVAIL"
IDLE_S, SHORT_IDLE_S = 1800, 600
SHORT = 0.25                        # share of RAM available, or of swap free, under which memory is short
IDLE_CORES = 0.02
GAP_S = 900                         # no pass for this long (sleep, timer stopped): what was idle is unknown again
STOP_S = 8

STATE = MACMON_DIR / "relief.json"
LOG = MACMON_DIR / "relief.jsonl"
UNIT = "aegis-relief"


def server(argv: list[str]) -> str:
    """"Gradle", "Kotlin" or "" -- from the main class, a whole argument of a Java program."""
    exe = os.path.basename((argv[0] if argv else "").replace("\\", "/")).lower()
    if exe not in ("java", "java.exe", "javaw.exe"):
        return ""
    return next((SERVERS[a] for a in argv[1:] if a in SERVERS), "")


def short_of_memory() -> bool:
    vm, sw = psutil.virtual_memory(), psutil.swap_memory()
    return vm.available < SHORT * vm.total or bool(sw.total and sw.free < SHORT * sw.total)


def _paused(p: psutil.Process) -> bool:
    """Stopped, or in a frozen group: doing nothing is then no sign of being useless."""
    if p.status() == psutil.STATUS_STOPPED:
        return True
    try:
        with open(f"/proc/{p.pid}/cgroup", encoding="utf-8") as fh:
            cg = fh.read().strip().rpartition("::")[2]
        with open(f"/sys/fs/cgroup{cg}/cgroup.events", encoding="utf-8") as fh:
            return re.search(r"^frozen 1$", fh.read(), re.M) is not None
    except OSError:
        return False


def _in_use(p: psutil.Process) -> bool:
    ask = getattr(p, "net_connections", None) or p.connections
    return any(c.status == psutil.CONN_ESTABLISHED for c in ask(kind="inet"))


def _started_more(p: psutil.Process) -> bool:
    """A child that is no build server: a program or a test the build launched."""
    for c in p.children(recursive=True):
        try:
            argv = c.cmdline()
        except psutil.NoSuchProcess:
            continue
        if not server(argv) and WORKER not in argv:
            return True
    return False


def why_kept(p: psutil.Process) -> str:
    """"" when nothing speaks against closing it but time. Anything unreadable keeps it."""
    try:
        if p.environ().get(KEEP) == "garder":
            return "asked to be kept"
        if _paused(p):
            return "paused"
        if _in_use(p):
            return "in use"
        if _started_more(p):
            return "runs another program"
    except GONE:
        return "not readable"
    return ""


def find() -> list[tuple[psutil.Process, str]]:
    out, me = [], psutil.Process().username()
    for p in psutil.process_iter():
        try:
            what = server(p.cmdline())
            if what and p.username() == me:
                out.append((p, what))
        except GONE:
            continue
    return out


def _held(p: psutil.Process) -> int:
    from .memory import _held
    try:
        return _held(p)[0]
    except GONE:
        return 0


def step(seen: dict, now: float, short: bool, act: bool = True) -> tuple[dict, list[dict]]:
    """One pass. ``seen`` is what the last one returned: {"pid:start": [cpu seconds, idle seconds, date]}.

    A pause neither counts nor starts the count again: the regulator may pause
    an idle server every few minutes, which must not keep it for ever."""
    keep, rows = {}, []
    for p, what in find():
        try:
            key, t = f"{p.pid}:{p.create_time():.0f}", p.cpu_times()
            cpu = t.user + t.system
        except GONE:
            continue
        old, why = seen.get(key), why_kept(p)
        dt = now - old[2] if old else 0
        idle = 0.0
        if 0 < dt <= GAP_S and why in ("", "paused") and cpu - old[0] <= IDLE_CORES * dt:
            idle = old[1] + (0 if why else dt)
        keep[key] = [cpu, idle, now]
        row = {"pid": p.pid, "what": what, "held": _held(p), "idle_s": int(idle), "why": why, "closed": False}
        if not why and idle >= (SHORT_IDLE_S if short else IDLE_S):
            row["due"] = True
            if act:
                row["why"] = close(p, what)
                row["closed"] = not row["why"]
                if row["closed"]:
                    keep.pop(key)
        rows.append(row)
    return keep, rows


def close(p: psutil.Process, what: str) -> str:
    """"" once it is gone, else why it is still there. psutil refuses a pid that changed hands."""
    try:
        why = "" if server(p.cmdline()) == what else "changed"
        why = why or why_kept(p)            # a build may have come since the first look
        if why:
            return why
        p.terminate()
        p.wait(STOP_S)
    except psutil.NoSuchProcess:
        pass
    except psutil.TimeoutExpired:
        return "still stopping"
    except GONE:
        return "not readable"
    return ""


def _load() -> dict:
    try:
        d = json.loads(STATE.read_text(encoding="utf-8"))
        return {str(k): [float(x) for x in v] for k, v in d.items() if len(v) == 3}
    except (OSError, ValueError, AttributeError, TypeError):
        return {}


def _write(seen: dict, rows: list[dict], now: float):
    tmp = STATE.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(seen), encoding="utf-8")
    os.replace(tmp, STATE)
    done = [r for r in rows if r["closed"]]
    if done:
        if LOG.exists() and LOG.stat().st_size > 1_000_000:
            os.replace(LOG, LOG.with_suffix(".old"))
        with open(LOG, "a", encoding="utf-8") as fh:
            for r in done:
                fh.write(json.dumps({"ts": int(now), "kind": "close", "pid": r["pid"], "what": r["what"],
                                     "held": r["held"], "idle_s": r["idle_s"]}) + "\n")


def run_relief(scan: bool = False, json_out: bool = False, install: bool | None = None) -> int:
    if install is not None:
        ok, why = schedule(install)
        print(why if not ok else "A pass every two minutes, from now on." if install else "Stopped and removed.")
        return 0 if ok else 1
    MACMON_DIR.mkdir(parents=True, exist_ok=True)
    now, short = time.time(), short_of_memory()
    seen, rows = step(_load(), now, short, act=not scan)
    if not scan:
        _write(seen, rows, now)
    if json_out:
        print(json.dumps({"short": short, "servers": rows, "freed": sum(r["held"] for r in rows if r["closed"])}))
        return 0
    wait = SHORT_IDLE_S if short else IDLE_S
    for r in rows:
        if r["closed"]:
            s = "closed"
        elif r["why"]:
            s = f"kept: {r['why']}"
        elif r.get("due"):
            s = "would be closed"
        else:
            s = f"idle for {r['idle_s'] // 60} min, closed at {wait // 60}"
        print(f"{r['what']} build server {r['pid']}, {format_size(r['held'])}: {s}")
    if not rows:
        print("No build server is running.")
    return 0


# ── every two minutes ────────────────────────────────────────────────────

def units(cmd: list[str], engine: str = "") -> dict[str, str]:
    import shlex
    run = " ".join(shlex.quote(c).replace("%", "%%") for c in cmd)
    env = f'Environment="AEGIS_ENGINE={engine.replace("%", "%%")}"\n' if engine else ""
    return {f"{UNIT}.service": "[Unit]\nDescription=AegisForge relief (closes the build servers nobody uses)\n\n"
                               f"[Service]\nType=oneshot\n{env}ExecStart={run}\nNice=10\nTimeoutStartSec=90\n",
            f"{UNIT}.timer": "[Unit]\nDescription=AegisForge relief, every two minutes\n\n[Timer]\nOnBootSec=3min\n"
                             "OnUnitActiveSec=2min\nAccuracySec=15s\n\n[Install]\nWantedBy=timers.target\n"}


def task_xml(cmd: list[str], user: str) -> str:
    """Windows: the sentinel's task, every two minutes instead of one."""
    from . import sentinel
    return sentinel._task_xml(cmd, user).replace("<Interval>PT1M</Interval>", "<Interval>PT2M</Interval>")


def _windows(on: bool) -> tuple[bool, str]:
    from . import sentinel
    from .platform_compat import system_exe
    exe = system_exe("schtasks.exe")
    if not on:
        r = sentinel._run([exe, "/delete", "/tn", UNIT, "/f"])
        return r.returncode == 0, (r.stderr or "").strip()
    cmd = sentinel._sample_cmd()
    if not cmd:
        return False, "no aegis command to start"
    domain, name = os.environ.get("USERDOMAIN", ""), os.environ.get("USERNAME", "")
    MACMON_DIR.mkdir(parents=True, exist_ok=True)
    f = MACMON_DIR / f".relief-task.{os.getpid()}.xml"
    try:
        f.write_text(task_xml(sentinel._prefer_pythonw(cmd[:-2] + ["relief"]), f"{domain}\\{name}" if domain and name else name),
                     encoding="utf-16")
        r = sentinel._run([exe, "/create", "/tn", UNIT, "/xml", str(f), "/f"])
    finally:
        f.unlink(missing_ok=True)
    return r.returncode == 0, (r.stderr or "").strip()


def schedule(on: bool) -> tuple[bool, str]:
    from pathlib import Path

    from . import sentinel
    if sys.platform == "win32":
        try:
            return _windows(on)
        except OSError as e:
            return False, str(e)
    if not sys.platform.startswith("linux"):
        return False, "The automatic pass exists on Linux and Windows. `aegis relief` works here, run by hand."
    folder = Path.home() / ".config/systemd/user"
    try:
        if not on:
            sentinel._run(["systemctl", "--user", "disable", "--now", f"{UNIT}.timer"])
            for n in units([]):
                (folder / n).unlink(missing_ok=True)
            sentinel._run(["systemctl", "--user", "daemon-reload"])
            return True, ""
        cmd = sentinel._sample_cmd()
        if not cmd:
            return False, "no aegis command to start"
        folder.mkdir(parents=True, exist_ok=True)
        for n, text in units(cmd[:-2] + ["relief"], os.environ.get("AEGIS_ENGINE", "")).items():
            (folder / n).write_text(text, encoding="utf-8")
        sentinel._run(["systemctl", "--user", "daemon-reload"])
        r = sentinel._run(["systemctl", "--user", "enable", "--now", f"{UNIT}.timer"])
        return r.returncode == 0, (r.stderr or "").strip()
    except OSError as e:
        return False, str(e)
