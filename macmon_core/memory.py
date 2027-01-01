"""Who holds the memory: by application, by AI session, and what looks forgotten.

`aegis ps` lists processes; an editor is seventy of them. Here a process counts
for the application it belongs to, with the memory that would really come back:
shared pages divided between those who share them, plus what was moved to swap
(Linux; elsewhere the resident size, said as such).

Two lists are worth acting on, and nothing here acts:
  - LEFT BEHIND: a program that carries the mark of an AI session
    (``CLAUDE_CODE_SESSION_ID``) which no longer runs;
  - IDLE: a phone emulator, a test browser, a build daemon or a development
    server that did nothing while measured and is more than an hour old.
"""
from __future__ import annotations

import json
import os
import re
import time

import psutil

from .platform_compat import IS_MAC
from .utils import format_size

GONE = (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, OSError)
MARK = "CLAUDE_CODE_SESSION_ID"
KEEP = "FIN_DE_TRAVAIL"                 # set to "garder": started to outlive its session
IDLE_AGE_S = 3600
IDLE_CORES = 0.02
IDLE_MIN = 100e6
SAMPLE_S = 2.0

EDITORS = {"code": "VS Code", "code helper": "VS Code", "cursor": "Cursor", "windsurf": "Windsurf"}
BROWSERS = {"chrome": "Chrome", "google chrome": "Chrome", "chromium": "Chromium", "firefox": "Firefox",
            "brave": "Brave", "msedge": "Edge", "safari": "Safari"}
# what is easily forgotten: (what it is, how to recognise it on "name command")
KINDS = (("Phone emulator", re.compile(r"^(qemu-system|emulator64|emulator\b)")),
         ("Test browser", re.compile(r"headless[-_]shell|--headless|chrome for testing|/ms-playwright/", re.I)),
         ("Build daemon", re.compile(r"GradleDaemon|KotlinCompileDaemon|kotlin-compiler|gradle-launcher", re.I)),
         ("Development server", re.compile(r"\b(vite|webpack|next dev|next-server|uvicorn|gunicorn|http\.server|"
                                           r"nodemon|streamlit|ng serve)\b")),
         ("Virtual screen", re.compile(r"^Xvfb\b")))


def kind_of(name: str, cmd: str) -> str:
    text = f"{name} {cmd}"
    return next((k for k, rx in KINDS if rx.search(text)), "")


def _exe(name: str, argv: list[str]) -> str:
    """The program's name, whole on macOS (15 characters in the process table) and without .exe."""
    n = os.path.basename((argv[0] if argv else "").replace("\\", "/")) or name
    n = n.lstrip("-").lower()
    n = n[:-4] if n.endswith(".exe") else n
    return re.sub(r"\s*\((renderer|gpu|plugin|service)\)$", "", n)


def application(p: dict, procs: dict[int, dict]) -> str:
    """The application this process belongs to: its nearest known ancestor, else its own name."""
    cur, seen = p, 0
    while cur and seen < 64:
        n = cur["name"]
        if n == "claude" or n == "codex":
            return "AI sessions"
        if kind_of(n, cur["cmd"]):
            return kind_of(n, cur["cmd"]) + "s"
        if n in EDITORS:
            return EDITORS[n]
        for k, label in BROWSERS.items():
            if n == k or n.startswith(k + " helper"):
                return label
        cur, seen = procs.get(cur["ppid"]), seen + 1
    n = p["name"]
    script = next((a for a in p["argv"][1:3] if a.endswith((".py", ".js"))), "")
    if re.match(r"(python|node)[\d.]*$", n) and script:
        return os.path.basename(script)
    return n or "?"


def _held(p: psutil.Process) -> tuple[int, bool]:
    """(bytes that would come back, exact?)"""
    if IS_MAC:          # the exact figure walks every memory region there and may never end, with the whole interpreter held
        return p.memory_info().rss, False
    try:
        f = p.memory_full_info()
        if hasattr(f, "pss"):
            return f.pss + getattr(f, "swap", 0), True
        if hasattr(f, "uss"):
            return f.uss, True
    except GONE:
        pass
    return p.memory_info().rss, False


def snapshot(sample_s: float = SAMPLE_S) -> dict[int, dict]:
    """Every process this user may read: {pid: {name, cmd, held, cores, age, session, keep, ...}}."""
    table, now = {}, time.time()
    for p in psutil.process_iter():
        try:
            argv = p.cmdline()
            t = p.cpu_times()
            table[p.pid] = (p, {"ppid": p.ppid(), "argv": argv, "cmd": " ".join(argv), "name": _exe(p.name(), argv),
                                "start": p.create_time(), "t0": t.user + t.system})
        except GONE:
            continue
    time.sleep(sample_s)
    out = {}
    for pid, (p, d) in table.items():
        try:
            t = p.cpu_times()
            d["cores"] = max(0.0, (t.user + t.system - d.pop("t0")) / sample_s) if sample_s else 0.0
            d["held"], d["exact"] = _held(p)
        except GONE:
            continue
        try:
            env = p.environ()
        except GONE:
            env = {}
        d.update(pid=pid, age=now - d["start"], session=env.get(MARK, ""), keep=env.get(KEEP) == "garder")
        out[pid] = d
    return out


def _live_sessions(procs: dict[int, dict]) -> set[str] | None:
    """Sessions whose program runs. None when one runs and cannot be named: then nothing is called left behind."""
    import glob
    live, known = set(), set()
    for f in glob.glob(os.path.expanduser("~/.claude*/sessions/*.json")):
        try:
            with open(f, encoding="utf-8") as fh:
                j = json.load(fh)
            if procs.get(int(j["pid"]), {}).get("name") == "claude":
                live.add(j["sessionId"])
                known.add(int(j["pid"]))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    agents = {pid for pid, p in procs.items() if p["name"] == "claude"}
    for pid, p in procs.items():                    # second source: whoever has a living agent above it
        cur, seen = procs.get(p["ppid"]), 0
        while p["session"] and cur and seen < 64:
            if cur["pid"] in agents:
                live.add(p["session"])
                known.add(cur["pid"])
                break
            cur, seen = procs.get(cur["ppid"]), seen + 1
    return live if agents <= known else None


def analyse(procs: dict[int, dict]) -> dict:
    """{"apps": [...], "left_behind": [...], "idle": [...]}, biggest first."""
    apps: dict[str, dict] = {}
    for p in procs.values():
        a = apps.setdefault(application(p, procs), {"held": 0, "count": 0, "cores": 0.0, "agents": 0, "windows": 0})
        a["held"] += p["held"]
        a["count"] += 1
        a["cores"] += p["cores"]
        a["agents"] += p["name"] in ("claude", "codex")
        a["windows"] += "--vscode-window-config" in p["cmd"]
    under_agent = set()
    for pid, p in procs.items():
        cur, seen = p, 0
        while cur and seen < 64:
            if cur["name"] in ("claude", "codex"):
                under_agent.add(pid)
                break
            cur, seen = procs.get(cur["ppid"]), seen + 1
    live = _live_sessions(procs)
    row = lambda p, what: {"pid": p["pid"], "what": what, "name": p["name"], "cmd": p["cmd"][:200], "held": p["held"],  # noqa: E731
                           "age_h": round(p["age"] / 3600, 1)}
    left = [] if live is None else [
        row(p, "session ended") for pid, p in procs.items()
        if p["session"] and p["session"] not in live and pid not in under_agent and not p["keep"]
        and p["name"] not in EDITORS and application(p, procs) not in EDITORS.values()]
    gone = {r["pid"] for r in left}
    idle = []
    for pid, p in procs.items():
        k = kind_of(p["name"], p["cmd"])
        if k and pid not in gone and not p["keep"] and p["age"] >= IDLE_AGE_S and p["cores"] <= IDLE_CORES \
                and p["held"] >= IDLE_MIN:
            idle.append(row(p, k))
    big = lambda r: -r["held"]  # noqa: E731
    return {"apps": sorted(({"name": n, **a, "cores": round(a["cores"], 1)} for n, a in apps.items()), key=big),
            "left_behind": sorted(left, key=big), "idle": sorted(idle, key=big),
            "exact": all(p["exact"] for p in procs.values())}


def report(sample_s: float = SAMPLE_S) -> dict:
    vm, sw = psutil.virtual_memory(), psutil.swap_memory()
    return {"total": vm.total, "available": vm.available, "swap_used": sw.used, "swap_total": sw.total,
            **analyse(snapshot(sample_s))}


def run_memory(json_out: bool = False, top: int = 15) -> int:
    from rich.table import Table
    from rich.text import Text

    from .utils import console
    r = report()
    if json_out:
        print(json.dumps(r))
        return 0
    t = Table(title="Who holds the memory", border_style="cyan")
    for c, kw in (("Application", {"overflow": "fold"}), ("Memory", {"justify": "right"}),
                  ("Processes", {"justify": "right"}), ("Cores", {"justify": "right"})):
        t.add_column(c, **kw)
    for a in r["apps"][:top]:
        n = a["name"]
        n += f" ({a['windows']} windows)" if a["windows"] else f" ({a['agents']})" if a["agents"] else ""
        t.add_row(Text(n), format_size(a["held"]), str(a["count"]), f"{a['cores']:.1f}")
    rest = r["apps"][top:]
    if rest:
        t.add_row(f"{len(rest)} others", format_size(sum(a["held"] for a in rest)), str(sum(a["count"] for a in rest)),
                  f"{sum(a['cores'] for a in rest):.1f}")
    console.print(t)
    console.print(f"{format_size(r['available'])} available of {format_size(r['total'])}, "
                  f"{format_size(r['swap_used'])} in swap")
    if not r["exact"]:
        console.print("[dim]Some sizes are the resident size: shared memory counts more than once.[/]")
    for key, title in (("left_behind", "Left behind by AI sessions that ended"), ("idle", "Idle for now, easily forgotten")):
        if r[key]:
            console.print(f"\n[bold]{title}[/] -- {format_size(sum(x['held'] for x in r[key]))}")
            for x in r[key][:10]:
                console.print(Text(f"  {x['pid']}  {format_size(x['held'])}  {x['age_h']} h  {x['what']}: {x['cmd'][:110]}"))
            if len(r[key]) > 10:
                console.print(f"  ... and {len(r[key]) - 10} more")
    if not r["left_behind"] and not r["idle"]:
        console.print("\n[green]Nothing left behind.[/]")
    else:
        console.print("\n[dim]Nothing was closed. `aegis kill <pid>` closes one you do not need.[/]")
    return 0
