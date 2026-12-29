"""CCleaner-equivalent system cleaner for macmon."""

import bisect
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path
from xml.sax.saxutils import escape as _xml_escape

import psutil

from rich.panel import Panel
from rich.progress import Progress, SpinnerColumn, TextColumn
from rich.table import Table

from .config import load_config
from .platform_compat import (
    IS_LINUX, IS_MAC, IS_WINDOWS, cache_dirs, is_junction, log_dirs, prune_junctions, temp_dirs, trash_refusal,
)
from .utils import (
    confirm_action,
    console,
    dir_size,
    err_console,
    format_size,
    disk_bytes,
    get_db,
    log_action,
    prune_dataless,
    removal_blocker,
    run_cmd,
    safe_stat,
)

try:
    from send2trash import send2trash
except ImportError:
    send2trash = None


def _trash_or_rm(path: Path, permanent: bool = False) -> bool:
    """Delete a path. Returns True only if the path is actually gone.

    Without --permanent, files go to Trash; if Trash fails the path is
    SKIPPED (never silently escalated to permanent deletion).
    """
    try:
        blocker = removal_blocker(path)
        if blocker:
            console.print(f"[yellow]  Skipped (refused, {blocker}): {path}[/]")
            return False
        if permanent:
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
            else:
                path.unlink(missing_ok=True)
            # Honor the contract in this function's docstring: True only when
            # the path is actually gone, never an unverified success.
            return not os.path.lexists(path)
        why = trash_refusal(path)
        if why:   # Windows would delete it for good and call it a success
            console.print(f"[yellow]Skipped ({why}): {path}[/]")
            return False
        if send2trash:
            try:
                send2trash(str(path))
                if os.path.lexists(path):
                    console.print(f"[yellow]  Skipped (still there after the move to Trash): {path}[/]")
                    return False
                return True
            except Exception as e:
                console.print(f"[yellow]  Skipped (Trash unavailable): {path} -- {e}[/]")
                console.print("[dim]  Use --permanent to force deletion without Trash.[/]")
                return False
        console.print(f"[yellow]  Skipped (send2trash not installed): {path}[/]")
        return False
    except (OSError, PermissionError) as e:
        console.print(f"[yellow]  Skipped ({e.__class__.__name__}): {path}[/]")
        return False


# ── Browser paths ────────────────────────────────────────────────────────

BROWSER_PATHS = {
    "chrome": Path.home() / "Library/Application Support/Google/Chrome",
    "chromium": Path.home() / "Library/Application Support/Chromium",
    "safari": Path.home() / "Library/Safari",
    "firefox": Path.home() / "Library/Application Support/Firefox/Profiles",
    "arc": Path.home() / "Library/Application Support/Arc",
    "brave": Path.home() / "Library/Application Support/BraveSoftware/Brave-Browser",
    "opera": Path.home() / "Library/Application Support/com.operasoftware.Opera",
    "edge": Path.home() / "Library/Application Support/Microsoft Edge",
}

BROWSER_CLEAN_PATTERNS = {
    "cache": ["Cache", "Code Cache", "GPUCache", "Media Cache", "ShaderCache", "GrShaderCache"],
    "cookies": ["Cookies", "Cookies.bak"],
    "history": ["History", "Archived History"],
    "sessions": ["Sessions", "Last Session", "Last Tabs"],
    "storage": ["Local Storage", "Session Storage", "IndexedDB", "Service Worker"],
    "crash": ["Crashpad/reports"],
    "misc": ["Top Sites", "Thumbnails", "Favicons"],
}

# Categories safe to clean by default (no logins, autofill, or history lost)
DEFAULT_BROWSER_CATEGORIES = ["cache", "crash"]

# Main HTTP disk caches live under ~/Library/Caches/<vendor>, not App Support
BROWSER_CACHE_DIRS = {
    "chrome": Path.home() / "Library/Caches/Google/Chrome",
    "chromium": Path.home() / "Library/Caches/Chromium",
    "firefox": Path.home() / "Library/Caches/Firefox/Profiles",
    "arc": Path.home() / "Library/Caches/Arc",
    "brave": Path.home() / "Library/Caches/BraveSoftware/Brave-Browser",
    "opera": Path.home() / "Library/Caches/com.operasoftware.Opera",
    "edge": Path.home() / "Library/Caches/Microsoft Edge",
}

# Process names used to refuse cleaning a running browser's databases
BROWSER_PROCESS_NAMES = {
    "chrome": ["Google Chrome"],
    "chromium": ["Chromium"],
    "safari": ["Safari"],
    "firefox": ["firefox"],
    "arc": ["Arc"],
    "brave": ["Brave Browser"],
    "opera": ["Opera"],
    "edge": ["Microsoft Edge"],
}

SAFARI_EXTRA = {
    # NOT ~/Library/WebKit/com.apple.Safari: that is WebsiteData (LocalStorage,
    # IndexedDB) -- site logins and offline data, not a cache.
    "cache": [
        Path.home() / "Library/Caches/com.apple.Safari",
    ],
}

# ── App-specific cleaners ────────────────────────────────────────────────

APP_CLEANERS = {
    "xcode_derived": {
        "name": "Xcode DerivedData",
        "path": Path.home() / "Library/Developer/Xcode/DerivedData",
    },
    "xcode_archives": {
        "name": "Xcode Archives",
        "path": Path.home() / "Library/Developer/Xcode/Archives",
        "risky": True,  # release dSYMs -- irreplaceable, opt-in only
    },
    "xcode_device_support": {
        "name": "Xcode Device Support",
        "path": Path.home() / "Library/Developer/Xcode/iOS DeviceSupport",
    },
    "sim_caches": {
        "name": "Simulator Caches",
        "path": Path.home() / "Library/Developer/CoreSimulator/Caches",
    },
    "vscode_vsix": {
        "name": "VSCode Cached VSIX",
        "path": Path.home() / "Library/Application Support/Code/CachedExtensionVSIXs",
    },
    "vscode_logs": {
        "name": "VSCode Logs",
        "path": Path.home() / "Library/Application Support/Code/logs",
    },
    "vscode_cached": {
        "name": "VSCode CachedData",
        "path": Path.home() / "Library/Application Support/Code/CachedData",
    },
    "vscode_obsolete": {
        "name": "VSCode Obsolete Extensions",
        "path": Path.home() / ".vscode/extensions/.obsolete",
        # The list of extensions VS Code must NOT load any more: without it an
        # uninstalled or superseded extension comes back.
        "risky": True,
    },
    "cursor_obsolete": {
        "name": "Cursor Obsolete",
        "path": Path.home() / ".cursor/extensions/.obsolete",
        "risky": True,  # same file as VS Code's
    },
    "slack_cache": {
        "name": "Slack Cache",
        "path": Path.home() / "Library/Application Support/Slack/Cache",
    },
    "spotify_cache": {
        "name": "Spotify Cache",
        "path": Path.home() / "Library/Application Support/Spotify/PersistentCache",
    },
    "jetbrains_cache": {
        "name": "JetBrains Caches",
        "path": Path.home() / "Library/Caches/JetBrains",
    },
    "gradle_cache": {
        "name": "Gradle Caches",
        "path": Path.home() / ".gradle/caches",
    },
    "maven_repo": {
        "name": "Maven Repository",
        "path": Path.home() / ".m2/repository",
        "risky": True,  # full local repo, expensive to re-download -- opt-in only
    },
    "cocoapods_cache": {
        "name": "CocoaPods Cache",
        "path": Path.home() / "Library/Caches/CocoaPods",
    },
    "cargo_cache": {
        "name": "Cargo Cache",
        "path": Path.home() / ".cargo/registry/cache",
    },
    "gem_cache": {
        "name": "Ruby Gem Cache",
        # Only the downloaded .gem archives -- NOT ~/.gem itself, which holds
        # installed gems and ~/.gem/credentials (RubyGems API key)
        "path": Path.home() / ".gem/ruby",
        "risky": True,
    },
    "zoom_cache": {
        "name": "Zoom Local Data",
        "path": Path.home() / "Library/Application Support/zoom.us/data",
        "risky": True,  # local databases (account, chats, meetings), not a cache
    },
}


# ── Main cleaner entry point ─────────────────────────────────────────────

def run_cleaner(
    scan: bool = False,
    run: bool = False,
    all_clean: bool = False,
    module: str = None,
    browsers: bool = False,
    all_browsers: bool = False,
    browser: str = None,
    cookies: bool = False,
    cache: bool = False,
    clipboard: bool = False,
    recent: bool = False,
    schedule: bool = False,
    permanent: bool = False,
    force_yes: bool = False,
    json_out: bool = False,
    system: bool = False,
):
    if system:
        if not IS_LINUX:
            console.print("[yellow]--system is for Linux: package archives, old journals and crash dumps.[/]")
            return
        from . import linux_cleaner
        linux_cleaner.run_system(scan=scan, force_yes=force_yes, json_out=json_out)
        return
    if permanent and not force_yes:
        console.print("[red bold]WARNING: --permanent will PERMANENTLY DELETE files (no Trash)![/]")
        if not confirm_action("Are you sure you want permanent deletion?"):
            return

    if clipboard:
        if scan:
            console.print("[dim]Preview: would clear the clipboard. Run without --scan to apply.[/]")
            return
        _clean_clipboard()
        return

    if recent:
        if scan:
            console.print("[dim]Preview: would clear macOS recent items lists. Run without --scan to apply.[/]")
            return
        _clean_recent_items(force_yes=force_yes)
        return

    if schedule:
        if scan:
            console.print("[dim]Preview: would install the weekly auto-clean LaunchAgent. Run without --scan to apply.[/]")
            return
        _setup_schedule()
        return

    if browsers or all_browsers or browser:
        _clean_browsers(
            scan_only=scan, all_browsers=all_browsers, browser_name=browser,
            cookies=cookies, cache=cache, permanent=permanent,
            force_yes=force_yes, json_out=json_out,
        )
        return

    if module:
        _clean_module(module, scan_only=scan, permanent=permanent, force_yes=force_yes)
        return

    # Full system clean
    if json_out:         # nothing but JSON on stdout
        with console.capture():
            rows = _scan_all()
        console.print_json(json.dumps(rows, default=str))
        return
    console.print(Panel("[bold]aegis clean[/] -- System Cleaner", border_style="cyan"))

    with Progress(SpinnerColumn(), TextColumn("{task.description}"), console=console) as progress:
        task = progress.add_task("Scanning...", total=None)
        results = _scan_all(lambda m: progress.update(task, description=m))
        progress.remove_task(task)

    # Display results
    total_size = sum(r["size"] for r in results)
    total_files = sum(r["count"] for r in results)

    table = Table(title="Cleanup Summary", border_style="cyan")
    table.add_column("Category", style="cyan", width=30)
    table.add_column("Items", justify="right", width=8)
    table.add_column("Size", justify="right", width=12)
    table.add_column("Action", width=10)

    for r in sorted(results, key=lambda x: x["size"], reverse=True):
        if r["size"] == 0:
            continue
        table.add_row(r["name"], str(r["count"]), format_size(r["size"]), "[dim]pending[/]")

    table.add_row("[bold]TOTAL[/]", f"[bold]{total_files}[/]", f"[bold]{format_size(total_size)}[/]", "")
    console.print(table)

    for r in not_touched():
        console.print(f"  Not touched: {r['name']}, {format_size(r['size'])} -- {r['command']}", markup=False)
    console.print("[dim]  Developer caches and old projects: `aegis gc`. Everything at once: `aegis checkup`.[/]")

    if scan:
        console.print("\n[dim]Preview only. Use --run or --all to clean.[/]")
        return

    if total_size == 0:
        console.print("[green]System is already clean![/]")
        return

    if all_clean:
        if confirm_action(f"Clean {format_size(total_size)} across {total_files} items?", force_yes=force_yes):
            _execute_clean(results, permanent)
    elif run:
        _interactive_clean(results, permanent, force_yes=force_yes)


def not_touched() -> list[dict]:
    """What a scan saw and will not remove, with what to do about it."""
    if IS_LINUX:
        from . import linux_cleaner
        return linux_cleaner.report_only()
    held = _split_browsers()[1] if _held is None else _held
    out = [{"name": r["name"], "size": r["size"], "count": r["count"],
            "command": "in use: close the program, then scan again"} for r in held if r["size"] > 0]
    return out + _old_installers() + _trash_size()


INSTALLERS = (".exe", ".msi", ".msix") if IS_WINDOWS else (".dmg", ".pkg", ".xip")
INSTALLER_DAYS = 30


def _old_installers(folder: Path | None = None, now: float | None = None) -> list[dict]:
    """Installers left at the top of Downloads. Reported only: they are the user's files."""
    cutoff, sizes = (now or time.time()) - INSTALLER_DAYS * 86400, []
    try:
        with os.scandir(folder or Path.home() / "Downloads") as it:
            for e in it:
                if e.name.lower().endswith(INSTALLERS) and e.is_file(follow_symlinks=False):
                    st = e.stat(follow_symlinks=False)
                    if max(_last_change(st), st.st_atime) < cutoff:
                        sizes.append(disk_bytes(st))
    except OSError:
        pass
    return [{"name": f"Installers in Downloads (unused for {INSTALLER_DAYS} days)", "size": sum(sizes),
             "count": len(sizes), "command": "your files: look in ~/Downloads"}] if sizes else []


def _trash_size() -> list[dict]:
    """What the Trash holds: cleaned files still take their space there."""
    if IS_WINDOWS:
        from . import windows_system
        size, n = windows_system.recycle_bin()
        how = "empty the Recycle Bin"
    else:
        trash, how = Path.home() / ".Trash", "empty the Trash in Finder"
        try:
            n = sum(1 for e in os.scandir(trash) if e.name != ".DS_Store")
        except OSError:                  # no Full Disk Access: unknown, so nothing is said
            return []
        size = dir_size(trash) if n else 0
    return [{"name": "Trash", "size": size, "count": n, "command": how}] if n else []


# browser rows the last full scan left alone because the browser is open
_held: list[dict] | None = None


def _split_browsers() -> tuple[list[dict], list[dict]]:
    """(caches of closed browsers, caches of open ones)."""
    rows = _windows_browser_rows() if IS_WINDOWS else _mac_browser_rows()
    running = _running_browsers({r["browser"] for r in rows})
    return [r for r in rows if r["browser"] not in running], [r for r in rows if r["browser"] in running]


def _scan_all(progress=None) -> list[dict]:
    """The full-clean preview: system junk + browser caches + app caches +
    user caches, each ``{"name", "size", "count", "paths"}``. Nothing is
    touched. ``progress(msg)`` narrates each phase (the CLI spinner, the app's
    funnel). Shared by ``aegis clean`` and the AegisForge app."""
    say = progress or (lambda m: None)
    if IS_LINUX:         # whole idle caches, last use instead of mtime, never an open file
        from . import linux_cleaner
        return linux_cleaner.scan(say)
    global _held
    results = []
    say("Scanning system junk...")
    results.extend(_scan_system_junk())
    say("Scanning browser caches...")
    idle, _held = _split_browsers()
    results.extend(idle)
    if IS_WINDOWS:
        from . import windows_system
        links = windows_system.broken_shortcuts()
        if links:
            results.append({"name": "Broken shortcuts", "size": sum(os.path.getsize(p) for p in links),
                            "count": len(links), "paths": links})
    say("Scanning app caches...")
    results.extend(_scan_app_caches())
    say("Scanning user caches...")
    # ~/Library/Caches also holds the browser / app caches listed above: do not
    # promise the same bytes twice.
    results.extend(_scan_user_caches({p for r in results for p in r["paths"]},
                                     held={p for r in _held for p in r["paths"]}))
    if IS_MAC:
        say("Checking what is open...")
        results, busy = _split_open(results, open_files())
        _held = _held + busy
    return results


# Folders that belong to an application while it runs, open file or not
_APP_FOLDERS = (("Library/Application Support/Code/logs", "/Visual Studio Code.app/"),
                ("Library/Application Support/Code/CachedData", "/Visual Studio Code.app/"),
                ("Library/Application Support/Slack/Cache", "/Slack.app/"),
                ("Library/Application Support/Spotify/PersistentCache", "/Spotify.app/"))


def open_files() -> list[str] | None:
    """Every file open on this Mac, sorted, plus the folders of the running
    applications above; None when it could not be read."""
    out, _, _ = run_cmd(["/usr/sbin/lsof", "-n", "-P", "-w", "-Fn"], timeout=45)   # rc 1 is usual: some are refused
    files = {ln[1:] for ln in out.splitlines() if ln.startswith("n/")}
    if len(files) < 50:
        return None
    running = {p.info["exe"] or "" for p in psutil.process_iter(["exe"])}
    for folder, app in _APP_FOLDERS:
        if any(app in e for e in running):
            files.add(str(Path.home() / folder) + "/")
    return sorted(files)


def _is_open(path: str, files: list[str]) -> bool:
    """``path`` is open, holds something open, or belongs to a running application."""
    i = bisect.bisect_left(files, path)
    if i < len(files) and files[i] == path:
        return True
    i = bisect.bisect_left(files, path + "/")
    return i < len(files) and files[i].startswith(path + "/")


def _split_open(rows: list[dict], files: list[str] | None) -> tuple[list[dict], list[dict]]:
    """(what nothing uses, what is in use). When the open files are unknown, a
    whole folder counts as in use; old temp files and logs have their own guard."""
    idle, busy = [], []
    for r in rows:
        if files is None:
            taken = [] if r.get("guard") else list(r["paths"])
        else:
            taken = [p for p in r["paths"] if _is_open(p, files)]
        if not taken:
            idle.append(r)
            continue
        gone = set(taken)
        size = sum(_path_size(p) for p in taken)
        busy.append({"name": r["name"], "size": size, "count": len(taken), "paths": taken})
        rest = [p for p in r["paths"] if p not in gone]
        if rest:
            idle.append(dict(r, paths=rest, count=len(rest), size=max(0, r["size"] - size)))
    return idle, busy


def _path_size(p: str) -> int:
    try:
        return dir_size(Path(p)) if os.path.isdir(p) else disk_bytes(os.lstat(p))
    except OSError:
        return 0


def _last_change(st) -> float:
    """When a temp file last changed in ANY way. mtime alone lies: `tar -x`,
    `cp -p` or a download restore the ORIGINAL date, so a file extracted a
    second ago can carry a 2019 mtime. ctime is set by the kernel. A mtime in
    the future wins the max(), so it never counts as old."""
    return max(st.st_mtime, st.st_ctime)


def _still_old(path: str, guard: dict) -> bool:
    """Re-check a previewed file right before it is removed: still a regular
    file, still old, and still reached inside the folder that was scanned (a
    parent swapped for a symlink would lead somewhere else)."""
    try:
        st = os.lstat(path)
    except OSError:
        return False
    if stat.S_ISDIR(st.st_mode) and guard.get("folders"):
        if not _all_old(path, guard["older_than"]):
            return False
    else:
        age = _last_change(st) if guard.get("strict") else st.st_mtime
        if not stat.S_ISREG(st.st_mode) or not age < guard["older_than"]:
            return False
    root = os.path.realpath(guard["root"]).rstrip(os.sep) + os.sep
    return (os.path.realpath(os.path.dirname(path)).rstrip(os.sep) + os.sep).startswith(root)


def _clean_paths(paths: list[str], permanent: bool = False, guard: dict = None) -> int:
    """Delete each path, returning the number of bytes actually freed.
    ``guard`` (set by the age-based scans) is re-checked per path: minutes can
    pass between the preview and the answer to the prompt."""
    freed = 0
    if IS_LINUX:         # something may have been opened since the preview
        from . import linux_cleaner
        paths = linux_cleaner.still_idle(paths)
    opened = open_files() if IS_MAC and paths else []
    for path in paths:
        try:
            if (opened is None and not guard and os.path.isdir(path)) or (opened and _is_open(path, opened)):
                console.print(f"[yellow]  Skipped (in use): {path}[/]")
                continue
            if guard and not _still_old(path, guard):
                continue
            p = Path(path)
            if not p.exists():
                continue
            if p.is_dir() and not p.is_symlink():
                size = dir_size(p)
            else:
                st = os.lstat(p)
                size = disk_bytes(st)
            if _trash_or_rm(p, permanent):
                freed += size
        except (OSError, PermissionError) as e:
            console.print(f"[red]  Error: {e}[/]")
    return freed


def _execute_clean(results: list[dict], permanent: bool = False) -> int:
    """Clean every path of every result (Trash-first unless ``permanent``).
    Returns the bytes actually freed."""
    total_freed = 0
    for r in results:
        if opened_since(r):
            console.print(f"[yellow]{r['name']} skipped: the browser was opened since the scan.[/]")
            continue
        total_freed += _clean_paths(r.get("paths", []), permanent, r.get("guard"))

    console.print(f"\n[green bold]Cleaned ~{format_size(total_freed)}[/]" + trash_note(total_freed, permanent))
    log_action("clean", f"freed ~{format_size(total_freed)}")
    _record_clean(sum(r["size"] for r in results), total_freed)
    return total_freed


def opened_since(row: dict) -> bool:
    """A browser cache whose browser was started between the preview and now."""
    return bool(row.get("browser")) and bool(_running_browsers({row["browser"]}))


def trash_note(freed: int, permanent: bool) -> str:
    """The Trash is on the same disk: the space comes back when it is emptied."""
    return "" if permanent or not freed else "\n[dim]It is in the Trash: empty it to get the space back.[/]"


def _record_clean(total: int, freed: int):
    """One scan_history row: what "Last Full Clean" and the weekly reminder read."""
    db = get_db()
    db.execute(
        "INSERT INTO scan_history (scan_type, total_size, freed_size) VALUES (?, ?, ?)",
        ("clean", total, freed),
    )
    db.commit()
    db.close()


def _interactive_clean(results: list[dict], permanent: bool = False, force_yes: bool = False):
    total_freed = 0
    for r in sorted(results, key=lambda x: x["size"], reverse=True):
        if r["size"] == 0:
            continue
        if confirm_action(f"  Clean {r['name']} ({format_size(r['size'])})?", force_yes=force_yes):
            freed = _clean_paths(r.get("paths", []), permanent, r.get("guard"))
            total_freed += freed
            console.print(f"  [green]Cleaned {r['name']} ({format_size(freed)})[/]")

    console.print(f"\n[green bold]Total freed: ~{format_size(total_freed)}[/]" + trash_note(total_freed, permanent))
    log_action("clean_interactive", f"freed ~{format_size(total_freed)}")
    if total_freed > 0:
        _record_clean(sum(r["size"] for r in results), total_freed)


# ── System Junk Scanner ──────────────────────────────────────────────────

def _scan_system_junk() -> list[dict]:
    results = []
    cfg = load_config()
    max_age_days = cfg.get("cleaner", {}).get("log_max_age_days", 7)
    cutoff = time.time() - (max_age_days * 86400)

    # User logs. log_dirs() is per-OS (macOS ~/Library/Logs; Linux ~/.local/state
    # + /var/log). On Windows it is empty, so this category is skipped cleanly.
    for log_dir in log_dirs():
        if log_dir.exists():
            # macOS keeps crash reports inside ~/Library/Logs; they have their
            # own category below and must not be counted in both.
            size, count, paths = _scan_old_files(log_dir, cutoff, skip={str(log_dir / "DiagnosticReports")})
            results.append({"name": "User Logs (old)", "size": size, "count": count, "paths": paths,
                            "guard": {"root": str(log_dir), "older_than": cutoff}})

    # Crash reports (individual files only; skip root-owned system dir when not
    # writable). These are macOS paths -- they simply do not exist elsewhere.
    for crash_dir in [
        Path.home() / "Library/Logs/DiagnosticReports",
        Path("/Library/Logs/DiagnosticReports"),
    ]:
        if crash_dir.exists() and os.access(crash_dir, os.W_OK):
            size, count, paths = _scan_dir_all(crash_dir)
            results.append({"name": f"Crash Reports ({crash_dir.name})", "size": size, "count": count, "paths": paths})

    # Temp files (3+ days old -- fresher files may be in active use). temp_dirs()
    # is per-OS: macOS TMPDIR + /private/tmp, Linux /tmp, Windows TEMP/TMP.
    three_days_ago = time.time() - 3 * 86400
    for tmppath in temp_dirs():
        size, count, paths = (_scan_old_temp_windows if IS_WINDOWS else _scan_old_files)(
            tmppath, three_days_ago, strict=True)
        name = "System Temp (old)" if str(tmppath) in ("/private/tmp", "/tmp") else "User Temp Files"
        results.append({"name": name, "size": size, "count": count, "paths": paths,
                        "guard": {"root": str(tmppath), "older_than": three_days_ago, "strict": True,
                                                       "folders": IS_WINDOWS}})

    if IS_WINDOWS:
        from . import windows_system
        for name, crash_dir in windows_system.crash_dirs():
            size, count, paths = _scan_dir_all(Path(crash_dir))
            results.append({"name": name, "size": size, "count": count, "paths": paths})

    return results


# Files that act as live markers for running processes -- never clean them
_TEMP_SKIP_SUFFIXES = (".lock", ".pid", ".sock")


def _is_protected_temp_name(name: str) -> bool:
    return name.startswith(".") or name.lower().endswith(_TEMP_SKIP_SUFFIXES)


def _is_protected_temp_file(f: Path) -> bool:
    return _is_protected_temp_name(f.name)


def _regular_files(directory: Path, skip: set = frozenset()):
    """(path, lstat) for every regular file under ``directory`` -- one
    ``lstat`` per entry instead of ``rglob`` + ``is_file`` + ``is_symlink`` +
    ``stat`` (three stat calls). Symlinks are neither followed nor yielded;
    unreadable subtrees are skipped, like ``rglob`` did. Another volume mounted
    below (``hdiutil attach -mountrandom /tmp``, sshfs in /tmp) is never
    entered: its old files are somebody's data, not our temp files."""
    try:
        dev = os.stat(directory).st_dev
        for root, dirs, files in os.walk(directory):
            dirs[:] = [d for d in dirs if os.path.join(root, d) not in skip
                       and _same_volume(os.path.join(root, d), dev)]
            prune_dataless(root, dirs)
            prune_junctions(root, dirs)
            if IS_WINDOWS:   # a running one-file PyInstaller program lives in %TEMP%/_MEI*
                dirs[:] = [d for d in dirs if not d.startswith("_MEI")]
            for fname in files:
                full = os.path.join(root, fname)
                try:
                    st = os.lstat(full)
                except OSError:
                    continue
                if stat.S_ISREG(st.st_mode):
                    yield full, st
    except (OSError, PermissionError):
        return


def _same_volume(path: str, dev: int) -> bool:
    try:
        return os.lstat(path).st_dev == dev
    except OSError:
        return False


def _scan_old_files(directory: Path, cutoff: float, strict: bool = False,
                    skip: set = frozenset()) -> tuple[int, int, list[str]]:
    """Files last modified before ``cutoff``. ``strict`` (temp folders) also
    requires the ctime to be that old, see ``_last_change``."""
    total_size = 0
    count = 0
    paths = []
    for full, st in _regular_files(directory, skip):
        if _is_protected_temp_name(os.path.basename(full)):
            continue
        # Windows: an unpacked installer keeps the archive's old mtimes; a file
        # created today is not "old" (st_ctime is the creation time on 3.11).
        born = getattr(st, "st_birthtime", st.st_ctime) if IS_WINDOWS else 0
        if max(_last_change(st) if strict else st.st_mtime, born) < cutoff:
            total_size += disk_bytes(st)
            count += 1
            paths.append(full)
    return total_size, count, paths


def _born(st) -> float:
    return getattr(st, "st_birthtime", None) or st.st_ctime


def _all_old(folder: str, cutoff: float) -> bool:
    """Nothing in ``folder`` changed or arrived since ``cutoff``, and all of it could be read."""
    def stop(e):
        raise e
    try:
        for root, dirs, files in os.walk(folder, onerror=stop):
            for n in dirs:
                p = os.path.join(root, n)
                if os.path.islink(p) or is_junction(Path(p)):
                    return False
            for n in files:
                st = os.lstat(os.path.join(root, n))
                if not stat.S_ISREG(st.st_mode) or max(_last_change(st), _born(st)) >= cutoff:
                    return False
    except OSError:
        return False
    return True


def _scan_old_temp_windows(directory: Path, cutoff: float, strict: bool = True) -> tuple[int, int, list[str]]:
    """Old entries of %TEMP%, whole: a folder goes entirely or not at all. A
    profile half emptied under a browser that still uses it is worse than none,
    and the Recycle Bin gets one entry instead of thousands."""
    total, paths = 0, []
    try:
        entries = list(os.scandir(directory))
    except OSError:
        return 0, 0, []
    for e in entries:
        if e.name.startswith("_MEI") or _is_protected_temp_name(e.name):
            continue                       # a running one-file PyInstaller program lives in _MEI*
        try:
            if e.is_symlink() or is_junction(Path(e.path)):
                continue
            st = os.lstat(e.path)
            if stat.S_ISDIR(st.st_mode):
                if _born(st) < cutoff and _all_old(e.path, cutoff):
                    size = dir_size(Path(e.path))
                    if size:
                        total += size
                        paths.append(e.path)
            elif stat.S_ISREG(st.st_mode) and max(_last_change(st), _born(st)) < cutoff:
                total += disk_bytes(st)
                paths.append(e.path)
        except OSError:
            continue
    return total, len(paths), paths


def _scan_dir_all(directory: Path) -> tuple[int, int, list[str]]:
    """Collect individual files inside a directory (never the directory itself)."""
    total_size = 0
    count = 0
    paths = []
    for full, st in _regular_files(directory):
        total_size += disk_bytes(st)
        count += 1
        paths.append(full)
    return total_size, count, paths


# ── Browser Scanner ──────────────────────────────────────────────────────

def _check_full_disk_access() -> bool:
    """Probe a TCC-protected path; False means Full Disk Access is missing."""
    safari_dir = Path.home() / "Library/Safari"
    if not safari_dir.exists():
        return True
    try:
        next(safari_dir.iterdir(), None)
        return True
    except PermissionError:
        return False


def _windows_browser_caches(names=None) -> list[dict]:
    """Cache folders of the browsers that are closed (Windows keeps the files of
    a running one locked, a clean would only half succeed)."""
    rows = _windows_browser_rows(names)
    running = _running_browsers({r["browser"] for r in rows})
    for b in sorted(running):
        # stderr: `clean --json` prints the results on stdout
        err_console.print(f"[yellow]{b.title()} is running -- skipping its cache. Quit it first.[/]")
    return [r for r in rows if r["browser"] not in running]


def _windows_browser_rows(names=None) -> list[dict]:
    from . import windows_system
    by: dict[str, list[str]] = {}
    for b, d in windows_system.browser_cache_dirs(names=names):
        by.setdefault(b, []).append(d)
    results = []
    for b, dirs in by.items():
        size = sum(dir_size(Path(d)) for d in dirs)
        if size > 0:
            results.append({"name": f"{b.title()} Cache", "size": size, "count": len(dirs), "paths": dirs, "browser": b})
    return results


def _mac_browser_rows() -> list[dict]:
    results = []
    if not _check_full_disk_access():
        console.print("[yellow]Note: Safari data is TCC-protected -- grant your terminal Full Disk Access to include it.[/]")
    for name, base_path in BROWSER_PATHS.items():
        if not base_path.exists():
            continue
        cache_size = 0
        cache_paths = []
        for pattern in BROWSER_CLEAN_PATTERNS.get("cache", []):
            for match in base_path.rglob(pattern):
                if match.is_dir():
                    s = dir_size(match)
                    cache_size += s
                    cache_paths.append(str(match))
        # Main HTTP disk cache lives under ~/Library/Caches/<vendor>
        vendor_cache = BROWSER_CACHE_DIRS.get(name)
        if vendor_cache and vendor_cache.exists():
            s = dir_size(vendor_cache)
            if s > 0:
                cache_size += s
                cache_paths.append(str(vendor_cache))
        if cache_size > 0:
            results.append({
                "name": f"{name.title()} Cache",
                "size": cache_size,
                "count": len(cache_paths),
                "paths": cache_paths,
                "browser": name,
            })

        # Crashpad
        for match in base_path.rglob("Crashpad/reports"):
            if match.is_dir():
                s = dir_size(match)
                if s > 0:
                    results.append({
                        "name": f"{name.title()} Crash Reports",
                        "size": s,
                        "count": 1,
                        "paths": [str(match)],
                        "browser": name,
                    })

    # Safari extra
    for cache_path in SAFARI_EXTRA.get("cache", []):
        if cache_path.exists():
            s = dir_size(cache_path)
            if s > 0:
                results.append({
                    "name": "Safari Cache",
                    "size": s,
                    "count": 1,
                    "paths": [str(cache_path)],
                    "browser": "safari",
                })

    return results


def _running_browsers(names) -> set[str]:
    """Return the subset of browser keys whose process is currently running."""
    wanted = {}
    table = BROWSER_PROCESS_NAMES
    if IS_WINDOWS:
        from .windows_system import BROWSER_EXES as table
    for key in names:
        for proc_name in table.get(key, []):
            wanted.setdefault(proc_name.lower(), set()).add(key)   # Chrome and Chromium share chrome.exe
    running = set()
    for p in psutil.process_iter(["name"]):
        name = (p.info["name"] or "").lower()
        if name in wanted:
            running |= wanted[name]
    return running


def _clean_browsers_windows(scan_only, browser_name, cookies, permanent, force_yes):
    from .windows_system import BROWSER_EXES
    if cookies:
        console.print("[yellow]On Windows aegis cleans browser caches only, never cookies or logins. "
                      "Clear them from the browser's own settings.[/]")
        return
    names = None
    if browser_name:
        if browser_name.lower() not in BROWSER_EXES:
            console.print(f"[red]Unknown browser: {browser_name}[/]")
            console.print(f"[dim]Available: {', '.join(BROWSER_EXES)}[/]")
            return
        names = [browser_name.lower()]
    results = _windows_browser_caches(names)
    if not results:
        console.print("[yellow]No browser cache to clean.[/]")
        return
    table = Table(title="Browser Cleanup", border_style="blue")
    table.add_column("Item", overflow="fold")
    table.add_column("Size", justify="right", width=12)
    for r in sorted(results, key=lambda x: x["size"], reverse=True):
        table.add_row(r["name"], format_size(r["size"]))
        for d in r["paths"]:
            table.add_row(f"[dim]  {d}[/]", "")
    total = sum(r["size"] for r in results)
    table.add_row("[bold]TOTAL[/]", f"[bold]{format_size(total)}[/]")
    console.print(table)
    if not scan_only and confirm_action(f"Clean {format_size(total)} of browser caches?", force_yes=force_yes):
        _execute_clean(results, permanent)


def _clean_browsers(
    scan_only: bool = False,
    all_browsers: bool = False,
    browser_name: str = None,
    cookies: bool = False,
    cache: bool = False,
    permanent: bool = False,
    force_yes: bool = False,
    json_out: bool = False,
):
    if IS_WINDOWS:
        _clean_browsers_windows(scan_only, browser_name, cookies, permanent, force_yes)
        return
    targets = {}
    if browser_name:
        if browser_name.lower() in BROWSER_PATHS:
            targets = {browser_name.lower(): BROWSER_PATHS[browser_name.lower()]}
        else:
            console.print(f"[red]Unknown browser: {browser_name}[/]")
            console.print(f"[dim]Available: {', '.join(BROWSER_PATHS.keys())}[/]")
            return
    elif all_browsers:
        targets = {k: v for k, v in BROWSER_PATHS.items() if v.exists()}
    else:
        # Interactive selection
        available = {k: v for k, v in BROWSER_PATHS.items() if v.exists()}
        if not available:
            console.print("[yellow]No browsers detected.[/]")
            return
        console.print("[bold]Detected browsers:[/]")
        for name, path in available.items():
            s = dir_size(path)
            console.print(f"  {name.title()}: {format_size(s)}")
        targets = available

    # Determine what to clean. Default is cache + crash reports only:
    # cookies/history/storage hold logins and user data and are opt-in.
    clean_categories = []
    if cache:
        clean_categories.append("cache")
    if cookies:
        clean_categories.append("cookies")
    if not clean_categories:
        clean_categories = list(DEFAULT_BROWSER_CATEGORIES)

    # Refuse to touch live browser databases (cookies etc.) while running
    risky_cats = [c for c in clean_categories if c not in ("cache", "crash")]
    if risky_cats:
        running = _running_browsers(targets.keys())
        for name in running:
            console.print(f"[yellow]{name.title()} is running -- skipping its {'/'.join(risky_cats)} data. Quit it first.[/]")
        targets = {k: v for k, v in targets.items() if k not in running}
        if not targets:
            return

    results = []
    for name, base_path in targets.items():
        if not base_path.exists():
            continue
        for cat in clean_categories:
            patterns = BROWSER_CLEAN_PATTERNS.get(cat, [])
            for pattern in patterns:
                for match in base_path.rglob(pattern):
                    st = safe_stat(match)
                    if st:
                        s = dir_size(match) if match.is_dir() else st.st_size
                        if s > 0:
                            results.append({
                                "name": f"{name.title()} - {cat}/{pattern}",
                                "size": s,
                                "count": 1,
                                "paths": [str(match)],
                            })
        if "cache" in clean_categories:
            vendor_cache = BROWSER_CACHE_DIRS.get(name)
            if vendor_cache and vendor_cache.exists():
                s = dir_size(vendor_cache)
                if s > 0:
                    results.append({
                        "name": f"{name.title()} - cache/{vendor_cache.name}",
                        "size": s,
                        "count": 1,
                        "paths": [str(vendor_cache)],
                    })
            if name == "safari":
                for cache_path in SAFARI_EXTRA.get("cache", []):
                    if cache_path.exists():
                        s = dir_size(cache_path)
                        if s > 0:
                            results.append({
                                "name": f"Safari - cache/{cache_path.name}",
                                "size": s,
                                "count": 1,
                                "paths": [str(cache_path)],
                            })
    if "firefox" in targets or "safari" in targets:
        console.print("[dim]Note: Firefox/Safari use their own layouts -- only their cache dirs are handled; cookies/history are not.[/]")

    total = sum(r["size"] for r in results)
    table = Table(title="Browser Cleanup", border_style="blue")
    table.add_column("Item", width=40)
    table.add_column("Size", justify="right", width=12)
    for r in sorted(results, key=lambda x: x["size"], reverse=True):
        table.add_row(r["name"], format_size(r["size"]))
    table.add_row("[bold]TOTAL[/]", f"[bold]{format_size(total)}[/]")
    console.print(table)

    if scan_only or total == 0:
        return

    if confirm_action(f"Clean {format_size(total)} of browser data?", force_yes=force_yes):
        _execute_clean(results, permanent)


# ── App Cache Scanner ────────────────────────────────────────────────────

def _scan_app_caches() -> list[dict]:
    results = []
    for key, info in APP_CLEANERS.items():
        if info.get("risky"):
            continue  # non-regenerable data: only via explicit --module
        path = info["path"]
        if path.exists():
            st = safe_stat(path)
            s = dir_size(path) if path.is_dir() else (st.st_size if st else 0)
            if s > 0:
                results.append({
                    "name": info["name"],
                    "size": s,
                    "count": 1,
                    "paths": [str(path)],
                })
    return results


# ── User Cache Scanner ───────────────────────────────────────────────────

def _scan_user_caches(already: set = frozenset(), held: set = frozenset()) -> list[dict]:
    """The 20 biggest cache folders. ``already``: paths another category lists;
    those are left out, and their size is taken off a folder containing them
    (Google/ contains Google/Chrome). ``held``: caches of open browsers; they
    and any folder around them are left out."""
    results = []

    # cache_dirs() is per-OS: macOS ~/Library/Caches; Windows INetCache only
    # (LOCALAPPDATA\Temp belongs to temp_dirs(), scanned with the 3-day guard);
    # Linux ~/.cache. On macOS this is exactly the single dir scanned before.
    entries = []
    for cache_root in cache_dirs():
        if not cache_root.exists():
            continue
        try:
            for d in cache_root.iterdir():
                if IS_WINDOWS and d.name.lower().startswith("content."):
                    continue   # Content.Outlook holds attachments the user opened (and may have edited)
                if d.is_dir() and not d.is_symlink() and not is_junction(d):
                    if str(d) in already or any(p == str(d) or p.startswith(str(d) + os.sep) for p in held):
                        continue
                    try:
                        s = dir_size(d) - sum(dir_size(Path(p)) for p in already
                                              if p.startswith(str(d) + os.sep))
                        entries.append((d, s))
                    except (OSError, PermissionError):
                        pass
        except (OSError, PermissionError):
            pass

    entries.sort(key=lambda x: x[1], reverse=True)
    top = entries[:20]
    total_size = sum(s for _, s in top)
    paths = [str(d) for d, _ in top]

    if total_size > 0:
        results.append({
            "name": "User Caches (top 20)",
            "size": total_size,
            "count": len(top),
            "paths": paths,
        })

    return results


# ── Module runner ────────────────────────────────────────────────────────

def _clean_module(module_name: str, scan_only: bool = False, permanent: bool = False, force_yes: bool = False):
    if module_name in APP_CLEANERS:
        info = APP_CLEANERS[module_name]
        path = info["path"]
        if not path.exists():
            console.print(f"[yellow]{info['name']} not found at {path}[/]")
            return
        st = safe_stat(path)
        s = dir_size(path) if path.is_dir() else (st.st_size if st else 0)
        console.print(f"[cyan]{info['name']}:[/] {format_size(s)}")
        if scan_only or s == 0:
            return
        if info.get("risky"):
            console.print(f"[yellow bold]WARNING: {info['name']} contains non-regenerable data.[/]")
        if confirm_action(f"Clean {format_size(s)}?", force_yes=force_yes):
            # _trash_or_rm returns False when the path was skipped (e.g. Trash
            # unavailable) -- only report success when it actually removed it.
            if _trash_or_rm(path, permanent):
                console.print(f"[green]Cleaned {info['name']} ({format_size(s)})[/]")
                log_action("clean_module", f"{module_name} freed {format_size(s)}")
    elif module_name == "xcode":
        for key in ["xcode_derived", "xcode_device_support", "sim_caches"]:
            _clean_module(key, scan_only, permanent, force_yes)
        console.print("[dim]Xcode Archives (release dSYMs) are not included: use --module xcode_archives.[/]")
    elif module_name == "vscode":
        for key in ["vscode_vsix", "vscode_logs", "vscode_cached"]:
            _clean_module(key, scan_only, permanent, force_yes)
    else:
        console.print(f"[yellow]Unknown module: {module_name}[/]")
        console.print(f"[dim]Available: {', '.join(APP_CLEANERS.keys())}, xcode, vscode[/]")


# ── Special cleaners ────────────────────────────────────────────────────

def _clean_clipboard():
    if not IS_MAC:
        console.print("[yellow]Clipboard clearing requires macOS.[/]")
        return
    try:
        subprocess.run(["pbcopy"], input=b"", timeout=5, capture_output=True)
        console.print("[green]Clipboard cleared.[/]")
        log_action("clean_clipboard")
    except (OSError, subprocess.TimeoutExpired) as e:
        console.print(f"[red]Could not clear clipboard: {e}[/]")


# Modern macOS (10.13+) stores recents here, not in com.apple.recentitems
_SHAREDFILELIST_DIR = Path.home() / "Library/Application Support/com.apple.sharedfilelist"
_RECENT_SFL_PREFIXES = (
    "com.apple.LSSharedFileList.RecentDocuments",
    "com.apple.LSSharedFileList.RecentApplications",
    "com.apple.LSSharedFileList.RecentHosts",
    "com.apple.LSSharedFileList.RecentServers",
)


def is_sfl(name: str) -> bool:
    """A sharedfilelist file, whatever the format version (.sfl2, .sfl3, .sfl4 ...)."""
    return re.fullmatch(r"\.sfl\d*", os.path.splitext(name)[1]) is not None


def _clean_recent_items(force_yes: bool = False):
    if not IS_MAC:
        console.print("[yellow]Clearing recent items requires macOS.[/]")
        return
    if not confirm_action("Clear macOS recent items lists?", force_yes=force_yes):
        return
    console.print("[cyan]Clearing recent items...[/]")
    cleared = 0
    if _SHAREDFILELIST_DIR.exists():
        for f in _SHAREDFILELIST_DIR.iterdir():
            if f.is_file() and f.name.startswith(_RECENT_SFL_PREFIXES) and is_sfl(f.name):
                if _trash_or_rm(f):
                    cleared += 1
                    console.print(f"  [green]Cleared {f.name}[/]")
    # Legacy prefs domains (pre-10.13, harmless if absent)
    commands = [
        (["defaults", "delete", "com.apple.recentitems"], "Recent Items (legacy)"),
        (["defaults", "delete", "com.apple.finder", "FXRecentFolders"], "Finder Recent Folders"),
    ]
    for cmd, name in commands:
        out, err, rc = run_cmd(cmd)
        if rc == 0:
            cleared += 1
            console.print(f"  [green]Cleared {name}[/]")
        else:
            console.print(f"  [dim]{name}: nothing to clear[/]")
    if cleared:
        console.print("[dim]Restart Finder (killall Finder) for menus to refresh.[/]")
    log_action("clean_recent")


def _setup_schedule():
    if not IS_MAC:
        console.print("[yellow]Scheduled auto-clean requires macOS (launchd).[/]")
        return
    plist_path = Path.home() / "Library/LaunchAgents/com.macmon.autoclean.plist"
    macmon_path = Path(__file__).parent.parent / "macmon.py"
    # XML-escape every path: a checkout or home under "Dev & Co" would
    # otherwise produce a plist launchd cannot parse (silent no-op job).
    py_x, macmon_x, log_x = (_xml_escape(str(v)) for v in (sys.executable, macmon_path, Path.home()))

    plist_content = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>com.macmon.autoclean</string>
    <key>ProgramArguments</key>
    <array>
        <string>{py_x}</string>
        <string>{macmon_x}</string>
        <string>clean</string>
        <string>--all</string>
        <string>-y</string>
    </array>
    <key>StartCalendarInterval</key>
    <dict>
        <key>Hour</key>
        <integer>3</integer>
        <key>Minute</key>
        <integer>0</integer>
        <key>Weekday</key>
        <integer>0</integer>
    </dict>
    <key>StandardOutPath</key>
    <string>{log_x}/.macmon/autoclean.log</string>
    <key>StandardErrorPath</key>
    <string>{log_x}/.macmon/autoclean.log</string>
</dict>
</plist>
"""
    plist_path.parent.mkdir(parents=True, exist_ok=True)
    if plist_path.exists():
        run_cmd(["launchctl", "unload", str(plist_path)])
    plist_path.write_text(plist_content)
    out, err, rc = run_cmd(["launchctl", "load", str(plist_path)])
    # The legacy `load` exits 0 even when it failed ("Load failed: 5: ...").
    if rc != 0 or "load failed" in (out + err).lower():
        console.print(f"[red]launchctl load failed: {(err or out).strip()}[/]")
        return
    console.print("[green]Auto-clean scheduled (weekly Sunday 3AM)[/]")
    console.print(f"[dim]Plist: {plist_path}[/]")
    log_action("schedule_clean", str(plist_path))
