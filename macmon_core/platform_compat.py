"""Cross-platform abstraction layer for macmon.

macmon began as a macOS-only tool. This module lets it run on Windows and
Linux too: the portable features (process/disk/dupes/network/docker) work
everywhere, while macOS-only features degrade gracefully via require_os().

Everything here is dependency-light (stdlib + psutil) and import-safe on every
platform -- importing this module must never raise, regardless of OS.
"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

IS_MAC = sys.platform == "darwin"
IS_WINDOWS = os.name == "nt" or sys.platform == "win32"
IS_LINUX = sys.platform.startswith("linux")

if IS_MAC:
    OS_NAME = "macOS"
elif IS_WINDOWS:
    OS_NAME = "Windows"
elif IS_LINUX:
    OS_NAME = "Linux"
else:
    import platform as _p
    OS_NAME = _p.system() or "unknown"


# ── The volume that "fills up" ───────────────────────────────────────────

def root_disk_path() -> str:
    """The path whose disk usage means "is the disk full".

    On macOS 10.15+ `/` is the sealed read-only SYSTEM volume (~10 GB). It shares
    its APFS container with the Data volume, so `free` agrees, but `used` and
    `percent` only count the system snapshot: a Mac with its Data volume at 91%
    reported "10.5% used". Every user file lives on /System/Volumes/Data.

    On Windows "/" means the root of the CURRENT drive: run from D:, the console
    measured D: while C: filled up. The system drive is the one that matters.
    """
    if IS_WINDOWS:
        return os.environ.get("SystemDrive", "C:").rstrip("\\/") + "\\"
    if IS_MAC and os.path.isdir("/System/Volumes/Data"):
        return "/System/Volumes/Data"
    return "/"


# ── Windows plumbing (every helper is a no-op elsewhere) ─────────────────

def no_window() -> dict:
    """subprocess kwargs that keep a console child from opening a window.

    The sampler runs under pythonw.exe and the app is windowed: neither owns a
    console, so Windows gives each console child (ping, schtasks, powershell)
    a brand new visible one."""
    return {"creationflags": 0x08000000} if os.name == "nt" else {}   # CREATE_NO_WINDOW


def system_exe(*parts: str) -> str:
    """Absolute path under %SystemRoot%\\System32. A bare name is looked up in
    the current directory before PATH by CreateProcess, so a file planted in the
    folder the user happens to be in would run instead."""
    root = os.environ.get("SystemRoot") or os.environ.get("windir") or "C:\\Windows"
    return "\\".join([root.rstrip("\\/"), "System32", *parts])


def powershell_exe() -> str:
    return system_exe("WindowsPowerShell", "v1.0", "powershell.exe")


_REPARSE_JUNCTION = 0xA0000003   # IO_REPARSE_TAG_MOUNT_POINT


def is_junction(path) -> bool:
    """A Windows directory junction. ``is_symlink()`` is False for one, so
    ``os.walk`` descends into it: a junction inside a cache or temp folder would
    lead the cleaner into the user's real files."""
    if not IS_WINDOWS:
        return False
    try:
        return getattr(os.lstat(path), "st_reparse_tag", 0) == _REPARSE_JUNCTION
    except OSError:
        return False


def prune_junctions(root: str, dirs: list[str]) -> None:
    """Drop the junctions from an ``os.walk`` dirs list, in place."""
    if IS_WINDOWS:
        dirs[:] = [d for d in dirs if not is_junction(os.path.join(root, d))]


def is_cloud_placeholder(st) -> bool:
    """An online-only file (OneDrive...): reading it downloads it."""
    # OFFLINE | RECALL_ON_OPEN | RECALL_ON_DATA_ACCESS
    return bool(getattr(st, "st_file_attributes", 0) & (0x1000 | 0x40000 | 0x400000))


def trash_refusal(path, drive_type=None) -> str | None:
    """Why this path cannot go to the Recycle Bin, or None.

    Windows keeps a Recycle Bin on fixed drives only. On a network share or a
    USB stick the shell call behind send2trash deletes PERMANENTLY and reports
    success, which would break the Trash-first promise."""
    if not IS_WINDOWS:
        return None
    p = os.path.abspath(str(path)).replace("/", "\\")
    if p.startswith("\\\\?\\") and p[5:6] == ":":
        p = p[4:]
    if p.startswith("\\\\"):
        return "network path, no Recycle Bin"
    if drive_type is None:
        def drive_type(root):
            import ctypes
            return ctypes.windll.kernel32.GetDriveTypeW(root)
    try:
        kind = drive_type(p[:2] + "\\")
    except Exception:
        return None
    return None if kind in (0, 3) else "not a fixed drive, no Recycle Bin"   # 0 = unknown, 3 = DRIVE_FIXED


# ── Load average (os.getloadavg is Unix-only) ────────────────────────────

def load_average() -> tuple[float, float, float]:
    """(1m, 5m, 15m) load average.

    Windows has no native load average: fall back to psutil, which emulates it
    with a background sampler, and to a CPU%-scaled estimate as a last resort.
    """
    try:
        return os.getloadavg()          # Unix: real kernel value
    except (AttributeError, OSError):
        pass
    try:
        import psutil
        la = psutil.getloadavg()
        # psutil emulates load average on Windows with a background sampler that
        # reports all-zero until it has warmed up (~5 min). macmon is a one-shot
        # CLI, so a fresh process never warms it up -- zeros here mean "no data",
        # not "idle". Fall through to a measured estimate instead.
        if any(la):
            return la
    except Exception:
        pass
    try:
        import psutil
        # interval=None would return 0.0 with no baseline, so measure a window
        pct = (psutil.cpu_percent(interval=0.15) or 0.0) / 100.0
        n = psutil.cpu_count(logical=True) or 1
        v = round(pct * n, 2)
        return (v, v, v)
    except Exception:
        return (0.0, 0.0, 0.0)


# ── Feature gating ───────────────────────────────────────────────────────

def require_os(*supported: str) -> str | None:
    """Return an explanatory message if the current OS is not in `supported`
    (e.g. require_os('macOS')), else None. Callers print the message and return."""
    if OS_NAME in supported:
        return None
    want = " or ".join(supported)
    return f"This feature requires {want} (current platform: {OS_NAME})."


# ── Platform directories ─────────────────────────────────────────────────

def cache_dirs() -> list[Path]:
    home = Path.home()
    if IS_MAC:
        return [home / "Library/Caches"]
    if IS_WINDOWS:
        # %LOCALAPPDATA% itself is NOT a cache dir -- it is the Windows
        # equivalent of ~/Library/Application Support and holds real user data
        # (LOCALAPPDATA\Google = Chrome profile, LOCALAPPDATA\Programs = where
        # VS Code is installed). Only return genuine cache locations.
        # LOCALAPPDATA\Temp is deliberately NOT listed here: it is already
        # covered by temp_dirs() (tempfile.gettempdir()), which the cleaner
        # scans file-by-file with a 3-day age guard. Listing it here too made
        # the cleaner queue fresh temp subdirs wholesale and double-count them.
        local = os.environ.get("LOCALAPPDATA")
        base = Path(local) if local else home / "AppData/Local"
        return [base / "Microsoft/Windows/INetCache"]
    return [Path(os.environ.get("XDG_CACHE_HOME", home / ".cache"))]


def temp_dirs() -> list[Path]:
    dirs = [Path(tempfile.gettempdir())]
    if IS_MAC:
        for p in ("/private/tmp",):
            dirs.append(Path(p))
    elif IS_LINUX:
        dirs.append(Path("/tmp"))
    # de-dup while preserving order
    seen, out = set(), []
    for d in dirs:
        if d not in seen and d.exists():
            seen.add(d); out.append(d)
    return out


def log_dirs() -> list[Path]:
    home = Path.home()
    if IS_MAC:
        return [home / "Library/Logs"]
    if IS_WINDOWS:
        return []  # Windows apps log under LOCALAPPDATA (covered by cache_dirs)
    # /var/log is system-owned (under sudo we would delete rotated syslog /
    # journal / audit archives) and ~/.local/state is XDG app state (nvim undo
    # history, tool DBs), not logs. Only the XDG log subdir is safe to sweep.
    return [home / ".local/state/log"]


def app_support_dir() -> Path:
    home = Path.home()
    if IS_MAC:
        return home / "Library/Application Support"
    if IS_WINDOWS:
        return Path(os.environ.get("APPDATA", home / "AppData/Roaming"))
    return Path(os.environ.get("XDG_CONFIG_HOME", home / ".config"))


# ── Notifications ────────────────────────────────────────────────────────

def _escape_applescript(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"')


def _escape_ps(s: str) -> str:
    """Escape a value for a single-quoted PowerShell literal.

    PowerShell escapes a single quote by doubling it. Required because alert
    text embeds data read off the machine (process names, ollama model names)
    and macmon's own alerts contain quotes, e.g. "lancez 'macmon sentinel'".
    """
    return s.replace("'", "''")


def notify(title: str, message: str):
    """Best-effort desktop notification on any platform."""
    try:
        if IS_MAC:
            subprocess.run(
                ["osascript", "-e",
                 f'display notification "{_escape_applescript(message)}" with title "{_escape_applescript(title)}"'],
                capture_output=True, timeout=5, stdin=subprocess.DEVNULL)
        elif IS_WINDOWS:
            # PowerShell balloon/toast via the shell (no external deps).
            # The text travels in the environment, never inside the script: it
            # embeds process names, and PowerShell also closes a '...' literal on
            # the typographic quotes (U+2018..U+201B), so escaping "'" alone let a
            # crafted process name run code.
            # ShowBalloonTip is async: without the sleep, PowerShell exits and
            # disposes the NotifyIcon before the balloon renders (rc=0, so the
            # failure is silent). Hold the process open, then dispose cleanly.
            ps = (
                "Add-Type -AssemblyName System.Windows.Forms, System.Drawing;"
                "$n = New-Object System.Windows.Forms.NotifyIcon;"
                "$n.Icon = [System.Drawing.SystemIcons]::Information;"
                "$n.Visible = $true;"
                "$n.ShowBalloonTip(5000, $env:AEGIS_TITLE, $env:AEGIS_BODY, 'Info');"
                "Start-Sleep -Seconds 6;"
                "$n.Dispose();"
            )
            env = dict(os.environ, AEGIS_TITLE=title.replace("\0", " ") or " ",
                       AEGIS_BODY=message.replace("\0", " ") or " ")
            subprocess.run([powershell_exe(), "-NoProfile", "-NonInteractive", "-Command", ps],
                           capture_output=True, timeout=12, stdin=subprocess.DEVNULL, env=env, **no_window())
        elif IS_LINUX:
            subprocess.run(["notify-send", title, message], capture_output=True, timeout=5,
                           stdin=subprocess.DEVNULL)
    except Exception:
        pass


# ── DNS flush ────────────────────────────────────────────────────────────

def dns_flush_cmds() -> list[list[str]]:
    if IS_MAC:
        return [["dscacheutil", "-flushcache"], ["killall", "-HUP", "mDNSResponder"]]
    if IS_WINDOWS:
        return [["ipconfig", "/flushdns"]]
    # linux: depends on resolver; try common ones
    return [["resolvectl", "flush-caches"]]
