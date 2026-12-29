"""The pressure regulator's hands on macOS and Windows (pressure.Host is the Linux one).

No cgroups there, so a group is a process tree this module remembers. Demoted
work gets a lower priority (nice 10, "below normal"): it keeps every idle core.
A pause suspends each process of the tree. The members are written to disk
BEFORE they are suspended, with their start time, so a crash still ends in a
resume and a reused pid is never touched.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time

import psutil

from .utils import MACMON_DIR

GROUPS = MACMON_DIR / "pressure-groups.json"
STALL, SHORT = 20.0, 5.0            # what pressure.py reads as "stalled" and as "getting short"
SWAP_RATE = 100e6                   # bytes per second to and from the swap: the machine is thrashing
GONE = (psutil.NoSuchProcess, psutil.AccessDenied, OSError)


def mac_level() -> int:
    """macOS' own verdict on memory: 1 normal, 2 warning, 4 critical."""
    import ctypes
    v, n = ctypes.c_int(0), ctypes.c_size_t(4)
    ctypes.CDLL(None).sysctlbyname(b"kern.memorystatus_vm_pressure_level", ctypes.byref(v), ctypes.byref(n), None, 0)
    return v.value


def base(argv: list[str], name: str) -> str:
    """The program's name, whole even when its folder holds spaces; no .exe."""
    n = (argv[0] if argv and argv[0] else name).replace("\\", "/").rpartition("/")[2].lstrip("-")
    return (n[:-4] if n.lower().endswith(".exe") else n).lower()


class PortableHost:
    hz = 100

    def __init__(self, slice_: str, relief: str = "", groups=GROUPS):
        self.slice, self.file, self.me = slice_, groups, psutil.Process().username()
        self.known: dict[tuple[int, int], tuple | None] = {}    # what never changes in a process: read once
        self.group: dict[tuple[int, int], str] = {}
        self.swap = None

    def memory(self) -> dict:
        ram = psutil.virtual_memory()
        share = ram.available / max(1, ram.total)
        if sys.platform == "win32":
            full = STALL if share < 0.05 else SHORT if share < 0.10 else 0.0
        else:
            s, now, level = psutil.swap_memory(), time.time(), mac_level()
            moved, last = s.sin + s.sout, self.swap
            self.swap = (moved, now)
            rate = (moved - last[0]) / max(0.1, now - last[1]) if last else 0
            full = STALL if level >= 4 or (level >= 2 and rate >= SWAP_RATE) else SHORT if level >= 2 else 0.0
        return {"full": full, "ram": share, "swap": 1.0}

    def processes(self) -> dict[int, dict]:
        out, seen = {}, {}
        for p in psutil.process_iter():
            try:
                key = (p.pid, int(p.create_time() * 100))
                fixed = self.known.get(key, 0)
                if fixed == 0:
                    argv = p.cmdline() if p.username() == self.me else None
                    fixed = (base(argv, p.name()), " ".join(argv)) if argv is not None else None
                seen[key] = fixed
                if fixed is None:
                    continue
                with p.oneshot():
                    t, rss, ppid = p.cpu_times(), p.memory_info().rss, p.ppid()
            except GONE:
                if p.pid and "key" in locals() and key[0] == p.pid:
                    seen.setdefault(key, None)      # not ours to read: do not ask again
                continue
            out[p.pid] = {"ppid": ppid, "name": fixed[0], "cmd": fixed[1], "nice": 0, "rss": rss, "start": key[1],
                          "ticks": int((t.user + t.system) * self.hz)}
        self.known = seen
        group = {}
        for pid, p in out.items():                  # a child belongs to the group of its parent
            up, chain = pid, []
            while up in out and len(chain) < 64 and (up, out[up]["start"]) not in self.group:
                chain.append(up)
                up = out[up]["ppid"]
            unit = self.group.get((up, out[up]["start"])) if up in out else None
            if unit:
                group[pid, p["start"]] = unit
            p["cg"] = f"/{self.slice}/{unit}" if unit else "/session.scope"
        self.group = group
        return out

    def _each(self, members, act) -> bool:
        ok = True
        for pid, start in members:
            try:
                p = psutil.Process(pid)
                if int(p.create_time() * 100) == start:
                    act(p)
            except psutil.NoSuchProcess:
                pass
            except (psutil.AccessDenied, OSError):
                ok = False
        return ok

    def prepare(self):
        pass

    def demote(self, pids: list[int], label: str) -> str | None:
        unit, members = f"aegis-{label}.scope", []
        low = psutil.BELOW_NORMAL_PRIORITY_CLASS if sys.platform == "win32" else 10
        for pid in pids:
            try:
                p = psutil.Process(pid)
                if sys.platform == "win32" or p.nice() < low:
                    p.nice(low)
                members.append((pid, int(p.create_time() * 100)))
            except GONE:
                continue
        self.group.update(dict.fromkeys(members, unit))
        return unit if members else None

    def _saved(self) -> dict:
        try:
            return json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _write(self, d: dict):
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps(d), encoding="utf-8")
        os.replace(tmp, self.file)

    def freeze(self, unit: str) -> bool:
        self.processes()                            # children born since the last step
        members = [list(k) for k, u in self.group.items() if u == unit]
        if not members:
            return False
        self._write({**self._saved(), unit: members})
        return self._each(members, lambda p: p.suspend())

    def thaw(self, unit: str) -> bool:
        saved = self._saved()
        if not self._each(saved.get(unit, []), lambda p: p.resume()):
            return False
        if saved.pop(unit, None) is not None:
            self._write(saved)
        return True

    def notify(self, msg: str, urgency: str):
        from . import sentinel
        sentinel._notify(f"{sentinel.ALERT_TITLE} pressure", msg, urgency)

    def relief(self) -> bool:
        return False

    def expendable(self, pid: int):
        pass

    def held_dead(self) -> list:
        return []


# ── start it at login ────────────────────────────────────────────────────
LABEL = "co.soclose.aegisforge.pressure"
TASK = "aegisforge-pressure"
UNIT = "aegis-pressure.service"


def command() -> list[str]:
    from . import sentinel
    cmd = sentinel._sample_cmd()
    return sentinel._prefer_pythonw(cmd[:-2] + ["pressure", "--watch"]) if cmd else []


def plist(cmd: list[str]) -> bytes:
    import plistlib
    return plistlib.dumps({"Label": LABEL, "ProgramArguments": cmd, "RunAtLoad": True, "KeepAlive": True,
                           "ProcessType": "Interactive", "ThrottleInterval": 10})


def task_xml(cmd: list[str], user: str) -> str:
    """The sentinel's task, started at logon, never cut short, started again after a crash."""
    import re

    from . import sentinel
    who = f"<UserId>{sentinel._xml_escape(user)}</UserId>" if user else ""
    logon = f"<LogonTrigger><Enabled>true</Enabled>{who}</LogonTrigger>"
    x = re.sub(r"<TimeTrigger>.*</TimeTrigger>", lambda _: logon,        # a user name holds a backslash
               sentinel._task_xml(cmd, user), flags=re.S)
    return x.replace("<ExecutionTimeLimit>PT5M</ExecutionTimeLimit>",
                     "<ExecutionTimeLimit>PT0S</ExecutionTimeLimit>"
                     ).replace("<Priority>7</Priority>", "<Priority>5</Priority>\n    <RestartOnFailure>"
                               "<Interval>PT1M</Interval><Count>99</Count></RestartOnFailure>")


def service(cmd: list[str]) -> str:
    import shlex
    run = " ".join(shlex.quote(c).replace("%", "%%") for c in cmd)
    return ("[Unit]\nDescription=AegisForge pressure regulator (heavy work gives way to the desktop)\n"
            "ConditionPathExists=/proc/pressure/memory\n\n[Service]\n"
            f"ExecStart={run}\nExecStopPost=-{run.replace('--watch', '--undo')}\nRestart=always\nRestartSec=5\n"
            "CPUWeight=1000\nMemoryMax=300M\n\n[Install]\nWantedBy=default.target\n")


def autostart(on: bool) -> tuple[bool, str]:
    """Start the regulator now and at every login, or stop it and forget it."""
    from pathlib import Path

    from . import sentinel
    from .platform_compat import system_exe
    run, cmd = sentinel._run, command()
    if on and not cmd:
        return False, "no aegis command to start"
    try:
        if sys.platform == "darwin":
            f, me = Path.home() / f"Library/LaunchAgents/{LABEL}.plist", f"gui/{os.getuid()}"
            run(["launchctl", "bootout", f"{me}/{LABEL}"])
            if not on:
                f.unlink(missing_ok=True)
                return True, ""
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(plist(cmd))
            for _ in range(10):                     # launchd needs a moment to let the old one go
                r = run(["launchctl", "bootstrap", me, str(f)])
                if r.returncode == 0:
                    break
                time.sleep(0.5)
        elif sys.platform == "win32":
            exe = system_exe("schtasks.exe")
            run([exe, "/end", "/tn", TASK])
            if not on:
                r = run([exe, "/delete", "/tn", TASK, "/f"])
                return r.returncode == 0, r.stderr.strip()
            domain, name = os.environ.get("USERDOMAIN", ""), os.environ.get("USERNAME", "")
            MACMON_DIR.mkdir(parents=True, exist_ok=True)
            f = MACMON_DIR / f".pressure-task.{os.getpid()}.xml"
            try:
                f.write_text(task_xml(cmd, f"{domain}\\{name}" if domain and name else name), encoding="utf-16")
                r = run([exe, "/create", "/tn", TASK, "/xml", str(f), "/f"])
            finally:
                f.unlink(missing_ok=True)
            if r.returncode == 0:
                r = run([exe, "/run", "/tn", TASK])
        else:
            if not on:
                r = run(["systemctl", "--user", "disable", "--now", UNIT])
                return r.returncode == 0, r.stderr.strip()
            if not Path(f"/usr/lib/systemd/user/{UNIT}").exists():      # the system already ships one: use it
                f = Path.home() / ".config/systemd/user" / UNIT
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text(service(cmd), encoding="utf-8")
                run(["systemctl", "--user", "daemon-reload"])
            r = run(["systemctl", "--user", "enable", "--now", UNIT])
        return r.returncode == 0, (r.stderr or "").strip()
    except (OSError, subprocess.SubprocessError) as e:
        return False, str(e)
