"""Network monitor and port manager for macmon."""

import json
import os
import re

import psutil
from rich.panel import Panel
from rich.table import Table

from . import aegis
from .platform_compat import IS_LINUX, IS_WINDOWS, dns_flush_cmds
from .utils import console, format_size, log_action, run_cmd


def run_network(
    listening: bool = False,
    established: bool = False,
    process: str = None,
    json_out: bool = False,
):
    if not json_out:
        console.print(Panel("[bold]aegis network[/] -- Network Connections", border_style="blue"))

    connections = []

    # Try psutil first, fall back to netstat/lsof
    hidden = {r["port"]: r for r in listeners() or [] if not r["pid"]} if IS_LINUX else {}
    try:
        for conn in psutil.net_connections(kind="inet"):
            if not conn.pid and not (IS_LINUX and conn.status == "LISTEN"):
                continue
            status = "UDP" if conn.status == "NONE" else conn.status      # a datagram socket has no state
            if listening and status != "LISTEN":
                continue
            if established and status != "ESTABLISHED":
                continue
            try:
                if not conn.pid:        # Linux hides the owner of another user's socket (sshd, docker...)
                    raise psutil.AccessDenied()
                p = psutil.Process(conn.pid)
                pname = p.name()
                ram = p.memory_info().rss
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                h = hidden.get(conn.laddr.port, {}) if conn.laddr else {}
                pname = "?" if conn.pid else h.get("process") or (f"({h['user']})" if h.get("user") else "(needs root)")
                ram = 0
            if process and process.lower() not in pname.lower():
                continue
            local = f"{conn.laddr.ip}:{conn.laddr.port}" if conn.laddr else "-"
            remote = f"{conn.raddr.ip}:{conn.raddr.port}" if conn.raddr else "-"
            connections.append({
                "pid": conn.pid, "process": pname, "local": local,
                "remote": remote, "status": status, "ram": ram,
            })
    except (psutil.AccessDenied, PermissionError):
        # Fallback: parse netstat output
        connections = _netstat_fallback(listening, established, process)

    if json_out:
        console.print_json(json.dumps(connections, default=str))
        return

    if not connections:
        console.print("[dim]No matching connections found.[/]")
        return

    # Deduplicate
    seen = set()
    unique = []
    for c in connections:
        key = (c["pid"], c["local"], c["remote"], c["status"])
        if key not in seen:
            seen.add(key)
            unique.append(c)

    # what another machine can reach first, then live connections, then the rest
    unique.sort(key=lambda x: (0 if x["status"] == "LISTEN" and is_exposed(x["local"].rsplit(":", 1)[0]) else
                               1 if x["status"] == "ESTABLISHED" else 2, x["process"].lower()))

    table = Table(title="Network Connections", border_style="blue")
    table.add_column("Process", width=18)
    table.add_column("PID", width=7, style="dim")
    table.add_column("Local", width=22)
    table.add_column("Remote", width=28)
    table.add_column("Status", width=14)
    table.add_column("RAM", width=10, justify="right")

    for c in unique[:60]:
        status_color = {
            "LISTEN": "cyan", "ESTABLISHED": "green",
            "CLOSE_WAIT": "yellow", "TIME_WAIT": "dim", "SYN_SENT": "yellow",
        }.get(c["status"], "white")
        table.add_row(
            c["process"][:18], str(c["pid"] or "-"), c["local"],
            c["remote"], f"[{status_color}]{c['status']}[/]",
            format_size(c["ram"]),
        )

    console.print(table)
    console.print(f"[dim]{min(len(unique), 60)} of {len(unique)} connections shown[/]")


# Linux hides the owner of another user's socket. Its uid is public, and so are the
# command lines: "--port 8080" or "-host-port 6380" in one of them names the program.
_KNOWN = {22: "sshd", 53: "systemd-resolved", 631: "cupsd", 5353: "avahi-daemon", 5432: "postgres", 6379: "redis-server",
          3306: "mariadbd", 7070: "anydesk", 80: "nginx", 443: "nginx", 5037: "adb", 11434: "ollama"}


def _tcp_uids(root: str = "/") -> dict:
    """{port: uid} of the listening TCP sockets, from /proc/net/tcp and tcp6."""
    out = {}
    for name in ("tcp", "tcp6"):
        try:
            with open(f"{root}proc/net/{name}") as fh:
                rows = fh.read().splitlines()[1:]
        except OSError:
            continue
        for row in rows:
            f = row.split()
            if len(f) > 7 and f[3] == "0A":
                out[int(f[1].rsplit(":", 1)[1], 16)] = int(f[7])
    return out


def _user_name(uid: int | None) -> str:
    try:
        import pwd
        return pwd.getpwuid(uid).pw_name
    except (ImportError, KeyError, TypeError):
        return "" if uid is None else f"uid {uid}"


def _uid(p) -> int | None:
    try:
        return p.uids().real
    except (psutil.Error, AttributeError):
        return None


def _guess_owner(port: int, procs: list[dict]) -> str:
    """The program of a hidden socket, from public facts; "" when nothing names it."""
    # the option that opens the port, not one that connects to it ("--upstream host:8080")
    rx = re.compile(rf"(?:port|listen|bind|addr\w*)[ =](?:\S*:)?{port}(?!\d)", re.I)
    for p in procs:
        if rx.search(p["cmd"]):
            return aegis._short_cmd(p)
    want = _KNOWN.get(port)
    return want if want and any(p["name"].startswith(want[:15]) for p in procs) else ""


def is_exposed(ip: str) -> bool:
    """Reachable from another machine (a firewall may still stand in front)."""
    return not (ip.startswith("127.") or ip in ("::1", "localhost") or ip.startswith("::ffff:127."))


def listeners() -> list[dict] | None:
    """Every listening TCP port once: {port, addrs, exposed, pid, process, user, ram,
    guessed}. Reachable ports first. None when the system does not answer."""
    try:
        conns = psutil.net_connections(kind="tcp")
    except (psutil.AccessDenied, PermissionError):
        return None
    rows: dict = {}
    for c in conns:
        if c.status != "LISTEN" or not c.laddr:
            continue
        r = rows.setdefault((c.laddr.port, c.pid), {"port": c.laddr.port, "addrs": [], "exposed": False, "pid": c.pid,
                                                    "process": "", "user": "", "ram": 0, "guessed": False})
        if c.laddr.ip not in r["addrs"]:
            r["addrs"].append(c.laddr.ip)
        r["exposed"] = r["exposed"] or is_exposed(c.laddr.ip)
    uids, procs = (_tcp_uids() if IS_LINUX else {}), None
    for r in rows.values():
        if r["pid"]:
            try:
                p = psutil.Process(r["pid"])
                r["process"], r["ram"], r["user"] = p.name(), p.memory_info().rss, p.username()
                if r["process"].lower().startswith(("python", "node", "java", "ruby", "php")):
                    r["process"] = aegis._short_cmd({"name": r["process"], "cmd": " ".join(p.cmdline())})
            except psutil.Error:
                pass
            continue
        uid = uids.get(r["port"])
        r["user"] = _user_name(uid)
        if procs is None:
            # a program of this user would not be hidden: a client of the port may be, so skip them
            mine = os.getuid() if hasattr(os, "getuid") else None
            procs = [{"name": p.info["name"] or "", "cmd": " ".join(p.info["cmdline"] or [])}
                     for p in psutil.process_iter(["name", "cmdline"]) if mine is None or _uid(p) != mine]
        r["process"] = _guess_owner(r["port"], procs)
        r["guessed"] = bool(r["process"])
    return sorted(rows.values(), key=lambda r: (not r["exposed"], r["port"]))


def _netstat_fallback(listening: bool, established: bool, process: str = None) -> list[dict]:
    """Parse netstat -anv output as fallback."""
    connections = []
    out, _, rc = run_cmd(["netstat", "-anv", "-p", "tcp"], timeout=10)
    if rc != 0:
        console.print("[yellow]Could not get network connections. Try running with sudo.[/]")
        return connections

    for line in out.splitlines():
        parts = line.split()
        if len(parts) < 6:
            continue
        if parts[0] not in ("tcp4", "tcp6", "tcp46"):
            continue

        local = parts[3] if len(parts) > 3 else "-"
        remote = parts[4] if len(parts) > 4 else "-"
        status = parts[5] if len(parts) > 5 else "?"

        if listening and status != "LISTEN":
            continue
        if established and status != "ESTABLISHED":
            continue

        # Get PID directly from netstat -anv output: newer macOS prints a
        # "process:pid" column, older releases a plain pid as the 9th field
        pid = 0
        pname = "?"
        ram = 0
        for tok in parts[6:]:
            m = re.search(r':(\d+)$', tok)
            if m:
                pid = int(m.group(1))
                break
        if pid == 0 and len(parts) <= 12 and len(parts) > 8:
            try:
                pid = int(parts[8])
            except ValueError:
                pid = 0
        if pid > 0:
            try:
                p = psutil.Process(pid)
                pname = p.name()
                ram = p.memory_info().rss
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass

        if process and process.lower() not in pname.lower():
            continue

        connections.append({
            "pid": pid, "process": pname, "local": local,
            "remote": remote, "status": status, "ram": ram,
        })

    return connections[:100]


def flush_dns_cache():
    console.print("[cyan]Flushing DNS cache...[/]")

    # Commands are platform-specific (from platform_compat): macOS uses
    # dscacheutil + killall mDNSResponder (need sudo), Windows uses
    # ipconfig /flushdns (no sudo), Linux uses resolvectl flush-caches.
    use_sudo = not IS_WINDOWS
    ok = True
    errors = []
    for cmd in dns_flush_cmds():
        _, err, rc = run_cmd(cmd, sudo=use_sudo)
        if rc != 0:
            ok = False
            if err:
                errors.append(err.strip())

    if ok:
        console.print("[green]DNS cache flushed successfully.[/]")
        log_action("flush_dns")
    else:
        console.print("[yellow]DNS flush completed with warnings.[/]")
        for err in errors:
            console.print(f"  [dim]{err}[/]")
