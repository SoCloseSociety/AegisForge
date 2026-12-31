#!/usr/bin/env python3
"""AegisForge (formerly macmon) - Mac Developer Monitor + System Cleaner CLI.

The command is `aegis`; `macmon` stays as a deprecated alias. This module keeps
its historical name (macmon.py) on purpose so no import or path breaks.
"""

import os
import sys
from pathlib import Path
from typing import List, Optional

# Fail fast and clearly: config.py needs stdlib tomllib (3.11+). Without this,
# an older interpreter dies on an obscure ImportError deep in config loading.
if sys.version_info < (3, 11):
    sys.exit(
        f"AegisForge (aegis) requires Python 3.11+ (running {sys.version_info.major}.{sys.version_info.minor}). "
        "Create a venv with a newer interpreter: python3.11 -m venv .venv"
    )

import typer
from rich.console import Console

# Ensure macmon_core is importable when run as a script from any directory
sys.path.insert(0, str(Path(__file__).parent))

__version__ = "1.7.0"   # keep in sync with pyproject.toml [project].version

app = typer.Typer(
    name="aegis",
    help="Mac Developer Monitor + System Cleaner -- CCleaner Pro level, 100% local.",
    no_args_is_help=False,
    rich_markup_mode="rich",
)
console = Console()


def _version_callback(value: bool):
    if value:
        typer.echo(f"aegis {__version__}")
        raise typer.Exit()


# ── Dashboard (default command) ──────────────────────────────────────────

@app.callback(invoke_without_command=True)
def main(
    ctx: typer.Context,
    version: bool = typer.Option(
        False, "--version", "-V", help="Print the version and exit.",
        callback=_version_callback, is_eager=True,
    ),
):
    """Launch the live dashboard if no subcommand given."""
    if ctx.invoked_subcommand is None:
        from macmon_core.dashboard import run_dashboard
        run_dashboard()


@app.command()
def dashboard(
    refresh: Optional[int] = typer.Option(
        None, "--refresh", "-r",
        help="Refresh interval in seconds (default: config dashboard.refresh_seconds, 2)",
    ),
):
    """Live system monitoring dashboard."""
    from macmon_core.dashboard import run_dashboard
    run_dashboard(refresh=refresh)


# ── Process Manager ──────────────────────────────────────────────────────

@app.command()
def ps(
    filter: Optional[str] = typer.Option(None, "--filter", "-f", help="Filter by category"),
    sort: str = typer.Option("cpu", "--sort", "-s", help="Sort by: cpu, ram, name, runtime"),
    tree: bool = typer.Option(False, "--tree", help="Show process hierarchy"),
    json_out: bool = typer.Option(False, "--json", help="JSON output"),
):
    """List dev-relevant processes."""
    from macmon_core.processes import list_processes
    list_processes(filter_cat=filter, sort_by=sort, tree=tree, json_out=json_out)


@app.command()
def kill(
    target: Optional[str] = typer.Argument(None, help="Process name or PID (omit with --category)"),
    category: Optional[str] = typer.Option(None, "--category", "-c", help="Kill entire category"),
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip confirmation"),
):
    """Kill a process by name or PID, or a whole category (--category node)."""
    from macmon_core.processes import kill_process
    kill_process(target=target, category=category, force_yes=yes)


@app.command()
def suspend(
    target: str = typer.Argument(..., help="Process name or PID"),
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip confirmation"),
):
    """Suspend (SIGSTOP) a process."""
    from macmon_core.processes import suspend_process
    suspend_process(target, force_yes=yes)


@app.command()
def resume(target: str = typer.Argument(..., help="Process name or PID")):
    """Resume (SIGCONT) a suspended process."""
    from macmon_core.processes import resume_process
    resume_process(target)


# ignore_unknown_options: a negative nice value (`aegis nice node -5`) must
# reach the int argument instead of being rejected as an unknown "-5" option.
@app.command(context_settings={"ignore_unknown_options": True})
def nice(
    target: str = typer.Argument(..., help="Process name or PID"),
    value: int = typer.Argument(..., help="Nice value (-20 to 19)"),
):
    """Renice a process (negative values need root: `sudo aegis nice node -5`)."""
    from macmon_core.processes import renice_process
    renice_process(target, value)


@app.command()
def quit(app_name: str = typer.Argument(..., help="Application name")):
    """Gracefully quit a macOS app via osascript."""
    from macmon_core.processes import quit_app
    quit_app(app_name)


@app.command()
def restart(app_name: str = typer.Argument(..., help="Application name")):
    """Quit and reopen a macOS app."""
    from macmon_core.processes import restart_app
    restart_app(app_name)


# ── Sweep (zombie/orphan/port killer) ───────────────────────────────────

@app.command()
def sweep(
    zombies: bool = typer.Option(False, "--zombies", help="Kill zombies only"),
    orphans: bool = typer.Option(False, "--orphans", help="Kill orphans only"),
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip confirmation"),
):
    """Hunt and kill zombie/orphan processes + stale locks."""
    from macmon_core.processes import run_sweep
    run_sweep(zombies_only=zombies, orphans_only=orphans, force_yes=yes)


@app.command()
def ports(
    free: Optional[int] = typer.Option(None, "--free", help="Free a specific port"),
    free_all_dev: bool = typer.Option(False, "--free-all-dev", help="Free all common dev ports"),
    show_all: bool = typer.Option(False, "--all", "-a", help="Also the ports only this machine can reach"),
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip confirmation"),
    json_out: bool = typer.Option(False, "--json", help="JSON output"),
):
    """Show which ports are open, to whom, and manage dev ports."""
    from macmon_core.processes import manage_ports
    manage_ports(free_port=free, free_all=free_all_dev, force_yes=yes, show_all=show_all, json_out=json_out)


# ── System Cleaner ──────────────────────────────────────────────────────

@app.command()
def checkup(
    json_out: bool = typer.Option(False, "--json", help="JSON output"),
):
    """One look at everything: security, health, space to recover, memory, startup. Changes nothing."""
    from macmon_core.checkup import run_checkup
    raise typer.Exit(run_checkup(json_out=json_out))


@app.command()
def clean(
    scan: bool = typer.Option(False, "--scan", help="Preview only, no deletion"),
    run: bool = typer.Option(False, "--run", help="Interactive clean"),
    all_clean: bool = typer.Option(False, "--all", help="Clean all safe categories"),
    module: Optional[str] = typer.Option(None, "--module", "-m", help="Run specific module"),
    browsers: bool = typer.Option(False, "--browsers", help="Browser cleaner"),
    all_browsers: bool = typer.Option(False, "--all-browsers", help="All browsers"),
    browser: Optional[str] = typer.Option(None, "--browser", help="Specific browser"),
    cookies: bool = typer.Option(False, "--cookies", help="Clean cookies"),
    cache: bool = typer.Option(False, "--cache", help="Clean cache"),
    clipboard: bool = typer.Option(False, "--clipboard", help="Clear clipboard"),
    recent: bool = typer.Option(False, "--recent", help="Clear recent items"),
    schedule: bool = typer.Option(False, "--schedule", help="Set auto-clean schedule"),
    permanent: bool = typer.Option(False, "--permanent", help="Use rm -rf instead of Trash"),
    system: bool = typer.Option(False, "--system", help="Linux: package archives, old journals, crash dumps (administrator)"),
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip confirmation"),
    json_out: bool = typer.Option(False, "--json", help="JSON output"),
):
    """CCleaner-equivalent system cleaner."""
    from macmon_core.cleaner import run_cleaner
    run_cleaner(
        scan=scan, run=run, all_clean=all_clean, module=module,
        browsers=browsers, all_browsers=all_browsers, browser=browser,
        cookies=cookies, cache=cache, clipboard=clipboard, recent=recent,
        schedule=schedule, permanent=permanent, force_yes=yes, json_out=json_out, system=system,
    )


# ── Dev Garbage Collector ────────────────────────────────────────────────

@app.command()
def gc(
    scan: bool = typer.Option(False, "--scan", help="Preview only"),
    clean_gc: bool = typer.Option(False, "--clean", help="Interactive clean"),
    all_gc: bool = typer.Option(False, "--all", help="Full auto nuke"),
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip confirmation"),
    permanent: bool = typer.Option(False, "--permanent", help="Use rm -rf"),
    json_out: bool = typer.Option(False, "--json", help="JSON output"),
):
    """Dev garbage collector: node_modules, venvs, docker, caches."""
    from macmon_core.gc import run_gc
    run_gc(scan=scan, clean=clean_gc, all_gc=all_gc, force_yes=yes, permanent=permanent, json_out=json_out)


# ── Privacy Cleaner ─────────────────────────────────────────────────────

@app.command()
def privacy(
    scan: bool = typer.Option(False, "--scan", help="List traces"),
    clean_priv: bool = typer.Option(False, "--clean", help="Interactive clean"),
    full: bool = typer.Option(False, "--full", help="Wipe all traces"),
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip confirmation"),
):
    """Privacy traces wiper."""
    from macmon_core.privacy import run_privacy
    run_privacy(scan=scan, clean=clean_priv, full=full, force_yes=yes)


# ── Health Check ─────────────────────────────────────────────────────────

@app.command()
def health(
    fix: bool = typer.Option(False, "--fix", help="Auto-fix safe issues"),
    report: bool = typer.Option(False, "--report", help="Save report"),
    json_out: bool = typer.Option(False, "--json", help="JSON output"),
):
    """Full system health check with /100 score."""
    from macmon_core.health import run_health
    run_health(fix=fix, report=report, json_out=json_out)


# ── Startup Manager ─────────────────────────────────────────────────────

@app.command()
def startup(
    list_items: bool = typer.Option(False, "--list", "-l", help="List all startup items"),
    disable: Optional[str] = typer.Option(None, "--disable", help="Disable an item"),
    enable: Optional[str] = typer.Option(None, "--enable", help="Enable an item"),
    delete: Optional[str] = typer.Option(None, "--delete", help="Delete an item"),
    broken: bool = typer.Option(False, "--broken", help="Show broken items"),
    audit: bool = typer.Option(False, "--audit", help="Flag suspicious items"),
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip confirmation"),
):
    """Manage startup/login items."""
    from macmon_core.startup import run_startup
    run_startup(
        list_items=list_items, disable=disable, enable=enable,
        delete=delete, broken=broken, audit=audit, force_yes=yes,
    )


# ── App Uninstaller ─────────────────────────────────────────────────────

@app.command()
def uninstall(
    app_name: Optional[str] = typer.Argument(None, help="Application name"),
    scan_only: bool = typer.Option(False, "--scan", help="Show leftovers only"),
    list_apps: bool = typer.Option(False, "--list", "-l", help="List all apps"),
    permanent: bool = typer.Option(False, "--permanent", help="Use rm -rf"),
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip confirmation"),
):
    """Full app uninstaller with leftover detection."""
    from macmon_core.uninstaller import run_uninstaller
    run_uninstaller(
        app_name=app_name, scan_only=scan_only, list_apps=list_apps,
        permanent=permanent, force_yes=yes,
    )


# ── Duplicate Finder ────────────────────────────────────────────────────

@app.command()
def dupes(
    paths: Optional[list[str]] = typer.Argument(None, help="Directories to scan"),
    scan: bool = typer.Option(False, "--scan", help="Preview only"),
    auto_keep_newest: bool = typer.Option(False, "--auto-keep-newest"),
    auto_keep_oldest: bool = typer.Option(False, "--auto-keep-oldest"),
    keep_in: Optional[str] = typer.Option(None, "--keep-in", help="Keep files in this path"),
    empty_dirs: bool = typer.Option(False, "--empty-dirs", help="Find empty directories"),
    broken_symlinks: bool = typer.Option(False, "--broken-symlinks", help="Find broken symlinks"),
    permanent: bool = typer.Option(False, "--permanent", help="Use rm -rf"),
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip confirmation"),
):
    """Duplicate file finder."""
    from macmon_core.duplicates import run_dupes
    target_paths = paths or [str(Path.home())]
    run_dupes(
        paths=target_paths, scan=scan, auto_keep_newest=auto_keep_newest,
        auto_keep_oldest=auto_keep_oldest, keep_in=keep_in,
        empty_dirs=empty_dirs, broken_symlinks=broken_symlinks,
        permanent=permanent, force_yes=yes,
    )


# ── Large File Finder ───────────────────────────────────────────────────

@app.command()
def memory(
    top: int = typer.Option(15, "--top", "-n", help="How many applications to list"),
    json_out: bool = typer.Option(False, "--json", help="JSON output"),
):
    """Who holds the memory, by application, and what looks forgotten."""
    from macmon_core.memory import run_memory
    raise typer.Exit(run_memory(json_out=json_out, top=top))


@app.command()
def bigfiles(
    path: str = typer.Argument(str(Path.home()), help="Directory to scan"),
    min_size: str = typer.Option("50MB", "--min", help="Minimum file size"),
    file_type: Optional[str] = typer.Option(None, "--type", help="Filter by extension"),
    older: Optional[int] = typer.Option(None, "--older", help="Days since last access"),
    json_out: bool = typer.Option(False, "--json", help="JSON output"),
):
    """Find large files."""
    from macmon_core.disk import find_big_files
    find_big_files(path=path, min_size=min_size, file_type=file_type, older=older, json_out=json_out)


# ── Disk Analyzer ───────────────────────────────────────────────────────

@app.command()
def disk(
    path: str = typer.Argument(str(Path.home()), help="Directory to analyze"),
    json_out: bool = typer.Option(False, "--json", help="JSON output"),
):
    """Disk usage analyzer."""
    from macmon_core.disk import analyze_disk
    analyze_disk(path=path, json_out=json_out)


# ── Network Monitor ─────────────────────────────────────────────────────

@app.command()
def network(
    listening: bool = typer.Option(False, "--listening", help="Only listening ports"),
    established: bool = typer.Option(False, "--established", help="Only active connections"),
    process: Optional[str] = typer.Option(None, "--process", help="Filter by process"),
    json_out: bool = typer.Option(False, "--json", help="JSON output"),
):
    """Network connections monitor."""
    from macmon_core.network import run_network
    run_network(listening=listening, established=established, process=process, json_out=json_out)


@app.command(name="flush-dns")
def flush_dns():
    """Flush DNS cache."""
    from macmon_core.network import flush_dns_cache
    flush_dns_cache()


# ── Autopilot Daemon ────────────────────────────────────────────────────

@app.command()
def auto(
    start: bool = typer.Option(False, "--start", help="Start daemon"),
    stop: bool = typer.Option(False, "--stop", help="Stop daemon"),
    status: bool = typer.Option(False, "--status", help="Show status"),
    log: bool = typer.Option(False, "--log", help="Tail log"),
):
    """Background autopilot daemon."""
    from macmon_core.autopilot import run_autopilot
    run_autopilot(start=start, stop=stop, status=status, log=log)


# ── Focus Mode ──────────────────────────────────────────────────────────

@app.command()
def focus():
    """Enter focus mode: quit non-essentials, purge RAM."""
    from macmon_core.autopilot import enter_focus
    enter_focus()


@app.command()
def restore():
    """Restore apps killed by focus mode."""
    from macmon_core.autopilot import restore_focus
    restore_focus()


# ── Purge RAM ────────────────────────────────────────────────────────────

@app.command()
def purge():
    """Purge inactive RAM (sudo purge)."""
    from macmon_core.processes import purge_ram
    purge_ram()


# ── Report ───────────────────────────────────────────────────────────────

@app.command()
def report(
    full: bool = typer.Option(False, "--full", help="Full report"),
    tail: bool = typer.Option(False, "--tail", help="Last 20 log events"),
    save: bool = typer.Option(False, "--save", help="Save to file"),
):
    """Session report."""
    from macmon_core.health import run_report
    run_report(full=full, tail=tail, save=save)


# ── Config ───────────────────────────────────────────────────────────────

@app.command()
def config(
    show: bool = typer.Option(False, "--show", help="Print full config"),
    init: bool = typer.Option(False, "--init", help="Create default config"),
    set_val: Optional[str] = typer.Option(None, "--set", help="Set key=value"),
    edit: bool = typer.Option(False, "--edit", help="Open in $EDITOR"),
):
    """Manage configuration."""
    from macmon_core.config import show_config, init_config, set_config, edit_config
    if init:
        init_config()
    elif show:
        show_config()
    elif set_val:
        if "=" in set_val:
            k, v = set_val.split("=", 1)
            set_config(k.strip(), v.strip())
        else:
            console.print("[red]Use format: --set key=value[/red]")
    elif edit:
        edit_config()
    else:
        show_config()


# ── Security ─────────────────────────────────────────────────────────────

@app.command()
def security(
    scan: bool = typer.Option(False, "--scan", help="Full security audit with score"),
    connections: bool = typer.Option(False, "--connections", help="Scan active connections"),
    firewall: bool = typer.Option(False, "--firewall", help="Firewall status"),
    malware: bool = typer.Option(False, "--malware", help="Malware indicator scan"),
    remote: bool = typer.Option(False, "--remote", help="Remote access tool detection"),
    rules: bool = typer.Option(False, "--rules", help="Show active security rules"),
    block_ip: Optional[str] = typer.Option(None, "--block-ip", help="Block an IP address"),
    unblock_ip: Optional[str] = typer.Option(None, "--unblock-ip", help="Unblock an IP address"),
    quarantine: Optional[str] = typer.Option(None, "--quarantine", help="Kill + block a process"),
    json_out: bool = typer.Option(False, "--json", help="JSON output"),
    apply: bool = typer.Option(False, "--apply", help="Linux: apply the low-risk fixes (root; never SSH/firewall)"),
):
    """Network security, malware detection & remote access monitor."""
    from macmon_core.security import run_security
    run_security(
        scan=scan, connections=connections, firewall=firewall,
        malware=malware, remote=remote, rules=rules,
        block_ip=block_ip, unblock_ip=unblock_ip,
        quarantine=quarantine, json_out=json_out, apply=apply,
    )


# ── Guard (safe autonomous remediation) ─────────────────────────────────

@app.command()
def guard(
    status: bool = typer.Option(False, "--status", help="Policy + last actions (default)"),
    log: bool = typer.Option(False, "--log", help="Recent guard log"),
    undo: bool = typer.Option(False, "--undo", help="Resume every paused process, restore every nice value"),
    mode: Optional[str] = typer.Option(None, "--mode", help="off | dry-run | act"),
    json_out: bool = typer.Option(False, "--json", help="JSON output"),
):
    """Safe autonomous remediation of runaway processes (allow-list, reversible, rate-limited)."""
    from macmon_core.sentinel import run_guard
    run_guard(status=status, log=log, undo=undo, mode=mode, json_out=json_out)


# ── Pressure regulator (Linux) ──────────────────────────────────────────

@app.command()
def pressure(
    watch: bool = typer.Option(False, "--watch", help="Run the regulator (the service does this)"),
    install: bool = typer.Option(False, "--install", help="Start it now and at every login"),
    uninstall: bool = typer.Option(False, "--uninstall", help="Stop it, resume everything, remove the service"),
    undo: bool = typer.Option(False, "--undo", help="Resume every group it paused"),
    slice_: str = typer.Option("aegisbatch.slice", "--slice", help="Low-weight systemd user slice for heavy work"),
    relief: str = typer.Option("", "--relief", help="systemd user unit to start when memory gets short (a clean-up)"),
    judge: str = typer.Option("", "--judge", help="Program asked before each pause: PROGRAM pausable UNIT (0 declare, 10 non-declare, else never)"),
    peer: str = typer.Option("", "--peer", help="State file of that program: the groups it paused itself are left alone"),
):
    """Heavy background work gives way to the desktop, and waits when memory stalls. Reversible."""
    from macmon_core.pressure import run_pressure
    raise typer.Exit(run_pressure(watch=watch, undo=undo, slice_=slice_, relief=relief, judge=judge, peer=peer,
                                  install=True if install else False if uninstall else None))


@app.command()
def relief(
    scan: bool = typer.Option(False, "--scan", help="Say what would be closed, close nothing"),
    json_out: bool = typer.Option(False, "--json", help="JSON output"),
    install: bool = typer.Option(False, "--install", help="Run by itself every two minutes (Linux, Windows)"),
    uninstall: bool = typer.Option(False, "--uninstall", help="Stop running by itself"),
):
    """Give memory back: close the Gradle and Kotlin build servers nobody uses any more."""
    from macmon_core.relief import run_relief
    raise typer.Exit(run_relief(scan=scan, json_out=json_out, install=True if install else False if uninstall else None))


# ── Phone settings over adb ─────────────────────────────────────────────

@app.command()
def phone(
    serial: Optional[str] = typer.Option(None, "--serial", "-s", help="Which phone, when several are connected"),
    apply: bool = typer.Option(False, "--apply", help="Apply the recommended settings (each one is re-read)"),
    with_: Optional[List[str]] = typer.Option(None, "--with", help="Also apply this optional setting (repeatable)"),
    undo: bool = typer.Option(False, "--undo", help="Put every changed setting back"),
    allow_app: bool = typer.Option(False, "--allow-app", help="Let the AegisForge app change settings by itself"),
    json_out: bool = typer.Option(False, "--json", help="JSON output"),
):
    """Android phone: battery and settings. Shows a plan; changes nothing without --apply."""
    from macmon_core.phone import run_phone
    raise typer.Exit(run_phone(serial=serial, do_apply=apply, also=with_, do_undo=undo,
                               allow=allow_app, json_out=json_out))


# ── Local dashboard (read-only) ─────────────────────────────────────────

@app.command()
def web(
    port: int = typer.Option(9137, "--port", help="Preferred loopback port (a free one if taken)"),
    open_browser: bool = typer.Option(False, "--open", help="Open it in the default browser"),
):
    """Serve the read-only dashboard on 127.0.0.1 (Ctrl-C to stop)."""
    import time as _t
    from macmon_core import app_webui
    _srv, real = app_webui.ensure_server(port)
    print(app_webui.url_for(real), flush=True)
    if open_browser:
        app_webui.open_in_browser(real)
    try:
        while True:
            _t.sleep(3600)
    except KeyboardInterrupt:
        app_webui.stop_server()


# ── Docker Management ───────────────────────────────────────────────────

@app.command()
def docker(
    status: bool = typer.Option(False, "--status", help="Docker overview"),
    containers: bool = typer.Option(False, "--containers", help="List all containers"),
    images: bool = typer.Option(False, "--images", help="List images"),
    volumes: bool = typer.Option(False, "--volumes", help="List volumes"),
    networks: bool = typer.Option(False, "--networks", help="List networks"),
    prune: bool = typer.Option(False, "--prune", help="Full Docker cleanup"),
    stop_all: bool = typer.Option(False, "--stop-all", help="Stop all containers"),
    restart_ctr: Optional[str] = typer.Option(None, "--restart", help="Restart a container"),
    logs: Optional[str] = typer.Option(None, "--logs", help="Tail container logs"),
    stats: bool = typer.Option(False, "--stats", help="Live container stats"),
    compose: bool = typer.Option(False, "--compose", help="List Compose projects"),
    scan: bool = typer.Option(False, "--scan", help="Docker security audit"),
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip confirmation"),
    json_out: bool = typer.Option(False, "--json", help="JSON output"),
):
    """Docker container, image & volume management."""
    from macmon_core.docker_mgr import run_docker
    run_docker(
        status=status, containers=containers, images=images,
        volumes=volumes, networks=networks, prune=prune,
        stop_all=stop_all, restart=restart_ctr, logs=logs,
        stats=stats, compose=compose, scan=scan,
        yes=yes, json_out=json_out,
    )


# ── Sentinel (ultra-light always-on monitor) ─────────────────────────────

@app.command()
def sentinel(
    sample: bool = typer.Option(False, "--sample", help="Take one measurement (called by the agent)"),
    install: bool = typer.Option(False, "--install", help="Arm the background sentinel (60s sampler)"),
    uninstall: bool = typer.Option(False, "--uninstall", help="Remove the background sentinel"),
    watch: bool = typer.Option(False, "--watch", "-w", help="Live tactical console"),
    status: bool = typer.Option(False, "--status", help="Agent + config status"),
    log: bool = typer.Option(False, "--log", help="Recent alerts"),
    pause: bool = typer.Option(False, "--pause", help="Pause sampling"),
    resume: bool = typer.Option(False, "--resume", help="Resume sampling"),
    force_purge: bool = typer.Option(False, "--force-purge", help="Free inactive RAM now"),
    force_clean: bool = typer.Option(False, "--force-clean", help="Scan then clean caches/temp"),
    force_focus: bool = typer.Option(False, "--force-focus", help="Quit non-essentials + purge"),
    test_notify: bool = typer.Option(False, "--test-notify", help="Send a test notification with the AegisForge icon"),
    enable_auto: bool = typer.Option(False, "--enable-auto", help="Enable auto-remediation on memory pressure"),
    disable_auto: bool = typer.Option(False, "--disable-auto", help="Disable auto-remediation (notify-only)"),
    aggressive: bool = typer.Option(False, "--aggressive", help="With --enable-auto: also auto-close idle AI sessions"),
    trim: bool = typer.Option(False, "--trim", help="Close idle AI sessions now (keeps the configured minimum)"),
    unload_ollama: bool = typer.Option(False, "--unload-ollama", help="Unload idle ollama models now (they reload on demand)"),
    setup_purge: bool = typer.Option(False, "--setup-purge", help="Allow purge without a password so auto-purge runs unattended"),
    reap: bool = typer.Option(False, "--reap", help="With --enable-auto: also auto-reap PROVEN leaked orphans (PID 1 + parent watched dying)"),
    reap_orphans: bool = typer.Option(False, "--reap-orphans", help="List proven leaked orphans and reap them now (asks first)"),
):
    """AegisForge sentinel: proactive monitor + tactical console."""
    from macmon_core.sentinel import run_sentinel
    run_sentinel(
        sample=sample, install_flag=install, uninstall_flag=uninstall,
        watch=watch, status=status, log=log, pause_flag=pause, resume_flag=resume,
        force_purge=force_purge, force_clean_flag=force_clean, force_focus=force_focus,
        test_notify_flag=test_notify, enable_auto_flag=enable_auto, disable_auto_flag=disable_auto,
        aggressive=aggressive, trim=trim, unload_ollama=unload_ollama, setup_purge_flag=setup_purge,
        reap=reap, reap_orphans=reap_orphans,
    )


# ── Deprecated `macmon` alias ────────────────────────────────────────────
# Renamed to AegisForge / `aegis` (2026-10). `macmon` keeps working for at least
# one release: same commands, same output, plus ONE line on stderr. install.sh's
# `macmon` wrapper runs this file with AEGISFORGE_INVOKED_AS=macmon; the pip /
# uv entry point calls macmon_alias() directly.
ALIAS = "macmon"
ALIAS_ENV = "AEGISFORGE_INVOKED_AS"
DEPRECATION_NOTICE = ("macmon is now 'aegis' (AegisForge): the 'macmon' alias still works "
                      "but will be removed in a future release.")


def _deprecation_notice() -> None:
    """Print the rename notice on stderr, interactive terminals only: a
    scheduled `macmon sentinel --sample` (launchd / cron / schtasks, every 60s)
    must not mail or log it every minute, and stdout (--json) is never touched."""
    try:
        interactive = sys.stderr.isatty()
    except (AttributeError, ValueError):
        interactive = False
    if interactive:
        print(DEPRECATION_NOTICE, file=sys.stderr)


def macmon_alias():
    """Console entry point of the deprecated `macmon` command."""
    # Not inherited by the subcommands the CLI spawns (a child is no alias call).
    os.environ.pop(ALIAS_ENV, None)
    _deprecation_notice()
    app(prog_name=ALIAS)


if __name__ == "__main__":
    if os.environ.get(ALIAS_ENV) == ALIAS:
        macmon_alias()
    else:
        app(prog_name="aegis")
