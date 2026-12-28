"""A cheap process table for the 60 s Linux sampler.

``psutil`` opens 5-6 files per process per pass and builds several objects for
each; with ~1000 processes, every minute, that was most of the sampler's CPU.
This reads ``/proc/<pid>/stat`` once per pass (one read gives the CPU times,
parent, state, tty, start time and RSS), then only what is left: cmdline, exe
and owner, and none of those for a kernel thread.

Rows have exactly the ``aegis.scan()`` shape and the psutil semantics the
detectors rely on (extended name, real uid, exe guess, "100 % = one core").
Nothing here acts on a process.
"""
from __future__ import annotations

import os
import time

_PF_KTHREAD = 0x00200000
_STATES = {"R": "running", "S": "sleeping", "D": "disk-sleep", "T": "stopped", "t": "tracing-stop",
           "Z": "zombie", "X": "dead", "x": "dead", "K": "wake-kill", "W": "waking", "I": "idle", "P": "parked"}


def _read(path: str, size: int = 4096) -> bytes:
    fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC)
    try:
        data = chunk = os.read(fd, size)
        while len(chunk) == size:
            chunk = os.read(fd, size)
            data += chunk
        return data
    finally:
        os.close(fd)


def _pids(root: str) -> list[int]:
    return sorted(int(d) for d in os.listdir(root) if d.isdigit())


def _stat(root: str, pid: int):
    """(comm, fields after the closing parenthesis) or None when it is gone."""
    try:
        raw = _read(f"{root}/{pid}/stat")
    except OSError:
        return None
    a, b = raw.find(b"("), raw.rfind(b")")
    if a < 0 or b < 0:
        return None
    return raw[a + 1:b].decode("utf-8", "surrogateescape"), raw[b + 2:].split()


def prime(root: str = "/proc") -> tuple[float, dict]:
    """CPU ticks of every process now: ``(clock, {pid: (starttime, ticks)})``."""
    ticks = {}
    for pid in _pids(root):
        s = _stat(root, pid)
        if s:
            f = s[1]
            ticks[pid] = (f[19], int(f[11]) + int(f[12]))
    return time.monotonic(), ticks


def _cmdline(root: str, pid: int) -> list[str]:
    try:
        data = _read(f"{root}/{pid}/cmdline", 16384).decode("utf-8", "surrogateescape")
    except OSError:
        return []
    if not data:
        return []
    sep = "\0" if data.endswith("\0") else " "      # setproctitle() users join with spaces
    if data.endswith(sep):
        data = data[:-1]
    args = data.split(sep)
    return data.split(" ") if sep == "\0" and len(args) == 1 and " " in data else args


def _exe(root: str, pid: int, args: list[str]) -> str:
    try:
        path = os.readlink(f"{root}/{pid}/exe").split("\0")[0]
        if path.endswith(" (deleted)") and not os.path.exists(path):
            path = path[:-10]
        if path:
            return path
    except OSError:
        pass                                          # another user's process
    if args and args[0].startswith("/") and os.path.isfile(args[0]) and os.access(args[0], os.X_OK):
        return args[0]
    return ""


def _real_uid(root: str, pid: int):
    """The owner. The directory's uid is the EFFECTIVE one, and root for any
    non-dumpable process, so a 0 is confirmed in ``status``."""
    try:
        uid = os.stat(f"{root}/{pid}").st_uid
        if uid:
            return uid
        for line in _read(f"{root}/{pid}/status").split(b"\n"):
            if line.startswith(b"Uid:"):
                return int(line.split()[1])
    except (OSError, ValueError, IndexError):
        return None
    return None


def table(primed: tuple[float, dict], root: str = "/proc", boot: float | None = None) -> list[dict]:
    """The process table, CPU measured since ``primed`` (a ``prime()`` result)."""
    import pwd
    if boot is None:
        import psutil
        boot = psutil.boot_time()
    t0, before = primed
    hz, page = os.sysconf("SC_CLK_TCK"), os.sysconf("SC_PAGE_SIZE")
    users: dict = {}
    out = []
    for pid in _pids(root):
        s = _stat(root, pid)
        if not s:
            continue
        now = time.monotonic()
        name, f = s
        ticks, prev = int(f[11]) + int(f[12]), before.get(pid)
        cpu = 0.0
        if prev and prev[0] == f[19] and now > t0:    # same pid AND same start: not a reused pid
            cpu = round(max(0, ticks - prev[1]) / hz / (now - t0) * 100, 1)
        tty_nr = int(f[4])
        if int(f[6]) & _PF_KTHREAD:
            args, exe, uid = [], "", 0
        else:
            args = _cmdline(root, pid)
            exe, uid = _exe(root, pid, args), _real_uid(root, pid)
        if len(name) >= 15 and args:                  # comm is cut at 15 characters
            full = os.path.basename(args[0])
            if full.startswith(name):
                name = full
        if uid not in users:
            try:
                users[uid] = pwd.getpwuid(uid).pw_name if uid is not None else ""
            except (KeyError, OverflowError):
                users[uid] = str(uid)
        out.append({"pid": pid, "ppid": int(f[1]), "name": name, "cmd": " ".join(args), "exe": exe,
                    "ct": int(f[19]) / hz + boot, "cpu": cpu, "rss": max(0, int(f[21])) * page,
                    "user": users[uid], "status": _STATES.get(f[0].decode(), "?"),
                    "tty": f"tty{tty_nr}" if tty_nr else None})
    return out
