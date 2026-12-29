"""One look at the whole machine: what is wrong, what can be recovered, and the
command for each. It changes nothing: every part is a preview that already
exists on its own (`security`, `health`, `clean`, `gc`, `memory`, `startup`).

A part that fails is said to have failed; it never counts as good news.
"""
from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor

from .platform_compat import IS_LINUX, IS_MAC, IS_WINDOWS
from .utils import format_size

WORTH = 50e6            # less than this is not worth a line
ORDER = {"fail": 0, "warn": 1, "info": 2}


def _security() -> dict:
    if IS_LINUX:
        from . import linux_security
        r = linux_security.audit()
    elif IS_WINDOWS:
        from . import windows_security
        r = windows_security.audit()
    else:
        from . import security
        score, findings = security._security_checks()
        r = {"score": score, "findings": findings}
    # the evidence goes with the finding: a connection may be gone a second later
    todo = [{"level": f["status"], "what": f"{f['name']}: {f['detail']}", "how": f.get("fix_hint") or "aegis security",
             "items": [str(i) for i in f.get("items") or []][:5]}
            for f in r["findings"] if f["status"] in ("fail", "warn")]
    return {"score": r["score"], "summary": f"{r['score']}/100", "todo": todo}


def _health() -> dict:
    from . import health
    checks = health._run_all_checks()
    score = health._calculate_score(checks)
    todo = [{"level": c["status"], "what": f"{c['name']}: {c['detail']}", "how": c.get("fix_hint") or "aegis health"}
            for c in checks if c["status"] in ("fail", "warn")
            and c["name"] != "Broken Startup Items"]           # the startup part names them
    return {"score": score, "summary": f"{score}/100", "todo": todo}


def _clean() -> dict:
    from . import cleaner
    cats = [c for c in cleaner._scan_all() if c["size"] > 0]
    size = sum(c["size"] for c in cats)
    todo = [{"level": "info", "what": f"{format_size(size)} of junk: " + _names(cats), "how": "aegis clean --run"}] \
        if size >= WORTH else []
    todo += [{"level": "info", "what": f"{r['name']}: {format_size(r['size'])}", "how": r["command"]}
             for r in cleaner.not_touched() if r["size"] >= WORTH]
    return {"size": size, "summary": format_size(size), "todo": todo}


def _developer() -> dict:
    from . import gc
    r = gc.collect()
    cats = [c for c in r["categories"] if not c.get("optional")]
    size = sum(c["size"] for c in cats)
    todo = [{"level": "info", "what": f"{format_size(size)} left by developer tools: " + _names(cats),
             "how": "aegis gc --clean"}] if size >= WORTH else []
    todo += [{"level": "info", "what": f"{c['name']}: {format_size(c['size'])}, not rebuilt by themselves",
              "how": "aegis gc --clean"} for c in r["categories"] if c.get("optional") and c["size"] >= WORTH]
    return {"size": size, "summary": format_size(size) + ("" if r["complete"] else " or more"), "todo": todo}


def _memory() -> dict:
    from . import memory
    r = memory.report()
    todo = []
    for key, what in (("left_behind", "left by AI sessions that ended"), ("idle", "held by programs that do nothing")):
        size = sum(x["held"] for x in r[key])
        if size >= WORTH:
            todo.append({"level": "info", "what": f"{format_size(size)} of memory {what} ({len(r[key])})",
                         "how": "aegis memory"})
    return {"available": r["available"], "total": r["total"],
            "summary": f"{format_size(r['available'])} free of {format_size(r['total'])}", "todo": todo}


def _startup() -> dict:
    if IS_LINUX:
        from . import linux_system
        items = linux_system.startup_items()
        broken = [i["name"] for i in items if i.get("broken")]
    elif IS_MAC:
        from . import startup
        items = startup._get_all_items()
        broken = [i["label"] for i in items if not i["binary_exists"] and not i["read_only"]]
    else:
        from . import windows_system
        items, _unread = windows_system.startup_items()
        broken = [i["name"] for i in items if i.get("broken")]
    todo = [{"level": "warn", "what": f"{len(broken)} broken startup item(s): " + ", ".join(broken[:4]),
             "how": "aegis startup --broken"}] if broken else []
    return {"count": len(items), "summary": f"{len(items)} items, {len(broken)} broken", "todo": todo}


def _names(cats: list[dict], top: int = 3) -> str:
    big = sorted(cats, key=lambda c: -c["size"])
    return ", ".join(c["name"] for c in big[:top]) + (f" and {len(big) - top} more" if len(big) > top else "")


PARTS = (("security", "Security", _security), ("health", "Health", _health), ("clean", "Junk files", _clean),
         ("developer", "Developer leftovers", _developer), ("memory", "Memory", _memory), ("startup", "Startup", _startup))


def report(parts=PARTS) -> dict:
    """{"parts": {key: {name, summary, seconds, ...}}, "todo": [...], "failed": [...]}, most serious first."""
    from .utils import console

    def one(fn):
        t = time.monotonic()
        said = console.capture()       # per thread: what a part prints must not land in the report
        try:
            with said:
                r = fn()
            r["notes"] = [ln.strip() for ln in said.get().splitlines() if ln.strip()][:6]
        except Exception as e:  # noqa: BLE001
            r = {"error": f"{type(e).__name__}: {e}"[:200], "summary": "could not be read", "todo": []}
        r["seconds"] = round(time.monotonic() - t, 1)
        return r
    with ThreadPoolExecutor(max_workers=3) as pool:        # three at a time: a look must not weigh on the machine
        done = list(pool.map(one, [fn for _, _, fn in parts]))
    out = {key: {"name": name, **r} for (key, name, _), r in zip(parts, done)}
    todo = [{"part": key, **t} for key, r in out.items() for t in r["todo"]]
    todo.sort(key=lambda t: ORDER.get(t["level"], 3))
    return {"parts": out, "todo": todo, "failed": [k for k, r in out.items() if "error" in r]}


def run_checkup(json_out: bool = False) -> int:
    from rich.table import Table
    from rich.text import Text

    from .utils import console
    if json_out:
        r = report()
        print(json.dumps(r, default=str))
        return 1 if r["failed"] else 0
    with console.status("Looking at the whole machine, about a minute..."):
        r = report()
    t = Table(title="Checkup", border_style="cyan")
    t.add_column("Part", style="cyan")
    t.add_column("Result", overflow="fold")
    t.add_column("To look at", justify="right")
    for p in r["parts"].values():
        t.add_row(p["name"], Text(p["summary"] + (f" ({p['error']})" if "error" in p else "")), str(len(p["todo"])))
    console.print(t)
    marks = {"fail": "[red]Important[/]", "warn": "[yellow]To check[/]", "info": "[cyan]Possible[/]"}
    for x in r["todo"]:
        console.print(f"\n{marks[x['level']]}", end="  ")
        console.print(Text(x["what"]))
        for i in x.get("items", []):
            console.print(Text(f"    - {i}"))
        console.print(Text(f"    {x['how']}", style="dim"))
    for p in r["parts"].values():
        for n in p.get("notes", []):
            console.print(Text(f"\n{p['name']}: {n}", style="dim"))
    if not r["todo"] and not r["failed"]:
        console.print("\n[green]Nothing to do.[/]")
    console.print("\n[dim]Nothing was changed.[/]")
    return 1 if r["failed"] else 0
