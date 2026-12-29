"""Windows parity for `aegis startup`, `aegis uninstall`, the Windows rows of
`aegis health` and the folders `aegis clean` may empty.

Same doctrine as linux_system: every read goes through the injectable ``Host``
of windows_security, and nothing changes without an explicit request.

  * startup --disable writes the same per-user "StartupApproved" flag as Task
    Manager's Startup tab (--enable puts it back). The entry itself is never
    edited. Machine-wide items and scheduled tasks are shown, never changed.
  * uninstall lists the Uninstall registry keys and starts the vendor's own
    uninstaller after a confirmation that `--yes` does not skip. Leftover
    folders are listed only: they may hold the user's data.
"""
from __future__ import annotations

import ntpath
import os
import re

from .linux_system import _find_item
from .platform_compat import system_exe
from .windows_security import HKCU, HKLM, Host, Unreadable, as_list, _int, pending_reboot

_CV = "Software\\Microsoft\\Windows\\CurrentVersion"
_CV32 = "SOFTWARE\\WOW6432Node\\Microsoft\\Windows\\CurrentVersion"
_APPROVED = _CV + "\\Explorer\\StartupApproved"


def expand(h: Host, text: str) -> str:
    """%VAR% expansion from the host's environment (unknown names stay as they are)."""
    return re.sub(r"%([^%]+)%", lambda m: h.env.get(m.group(1).upper(), m.group(0)), text or "")


_EXE = re.compile(r"^(.+?\.(?:exe|com|bat|cmd|vbs|js|ps1|scr|lnk|msi))(?=[\s\",]|$)", re.I)


def split_command(h: Host, cmd: str) -> tuple[str, str]:
    """(program, raw arguments) of a registry command line.

    An unquoted path with spaces is ambiguous (``C:\\Program Files\\A B\\x.exe
    -y``): take the shortest prefix that exists on disk, else the first one that
    ends in a program extension."""
    cmd = expand(h, (cmd or "").strip())
    if cmd.startswith('"'):
        exe, _, rest = cmd[1:].partition('"')
        return exe.strip(), rest.strip()
    words = cmd.split(" ")
    for i in range(1, len(words) + 1):
        cand = " ".join(words[:i])
        if ntpath.isabs(cand) and ntpath.splitext(cand)[1] and h.exists(cand):
            return cand, " ".join(words[i:]).strip()
    m = _EXE.match(cmd)
    if m:
        return m.group(1), cmd[m.end():].strip()
    return words[0] if words else "", " ".join(words[1:]).strip()


# ── startup ───────────────────────────────────────────────────────────────

# Download-and-run one-liners, hidden or encoded PowerShell, script hosts fed
# from a URL, programs started from a temp or a world-writable folder.
_SUSPICIOUS = tuple(re.compile(p, re.I) for p in (
    r"(powershell|pwsh)(\.exe)?\b.*\s-(e|en|enc|enco\w*)\s",
    r"(powershell|pwsh)(\.exe)?\b.*(downloadstring|downloadfile|invoke-webrequest|\biwr\b|\biex\b)",
    r"mshta(\.exe)?\b.*(https?:|javascript:|vbscript:)", r"rundll32(\.exe)?\b.*javascript:",
    r"regsvr32(\.exe)?\b.*/i:\s*https?:", r"(wscript|cscript)(\.exe)?\b.*\\(appdata|temp)\\",
    r"\\appdata\\local\\temp\\", r"\\windows\\temp\\", r"\\users\\public\\"))

_TASKS_PS = (
    "$t=@(Get-ScheduledTask|Where-Object{$_.TaskPath -notlike '\\Microsoft\\*'}|ForEach-Object{[pscustomobject]@{"
    "name=$_.TaskName;path=$_.TaskPath;state=[int]$_.State;"
    "exec=@($_.Actions|ForEach-Object{(($_.Execute)+' '+($_.Arguments)).Trim()})}});"
    "ConvertTo-Json -Depth 4 -Compress -InputObject $t"
)


def _approved(h: Host, hive: str, sub: str) -> dict:
    """{lowercase item name: enabled}. First byte even = on, odd = off."""
    try:
        vals = h.registry.values(hive, f"{_APPROVED}\\{sub}") or {}
    except Unreadable:
        return {}
    return {k.lower(): not (v[0] & 1) for k, v in vals.items() if isinstance(v, (bytes, bytearray)) and v}


def _item(h: Host, kind, ident, scope, path, cmd, enabled, approved=None) -> dict:
    exe, _ = split_command(h, cmd)
    full = expand(h, cmd)
    # Only an absolute path is proof: a bare name resolves through PATH and App Paths.
    broken = bool(ntpath.isabs(exe)) and ntpath.splitdrive(exe)[0] != "" and not h.exists(exe)
    return {"kind": kind, "id": ident, "name": ident, "scope": scope, "path": path, "exec": full,
            "enabled": enabled, "broken": broken, "approved": approved,
            "suspicious": any(rx.search(full) for rx in _SUSPICIOUS)}


def startup_folders(h: Host) -> list[tuple[str, str]]:
    tail = "Microsoft\\Windows\\Start Menu\\Programs\\Startup"
    return [(scope, ntpath.join(h.env[var], tail)) for scope, var in (("user", "APPDATA"), ("system", "PROGRAMDATA"))
            if h.env.get(var)]


def startup_items(h: Host | None = None) -> tuple[list[dict], list[str]]:
    """(items, sources that could not be read)."""
    h = h or Host()
    items, missing = [], []
    for scope, hive, key, sub in (("user", HKCU, _CV + "\\Run", "Run"), ("system", HKLM, _CV + "\\Run", "Run"),
                                  ("system", HKLM, _CV32 + "\\Run", "Run32"),
                                  ("user", HKCU, _CV + "\\RunOnce", None), ("system", HKLM, _CV + "\\RunOnce", None)):
        try:
            vals = h.registry.values(hive, key) or {}
        except Unreadable:
            missing.append(f"{hive}\\{key}")
            continue
        state = _approved(h, hive, sub) if sub else {}
        for name, cmd in sorted(vals.items()):
            if not name or not isinstance(cmd, str) or not cmd.strip():
                continue
            items.append(_item(h, "run" if sub else "run-once", name, scope, f"{hive}\\{key}", cmd,
                               state.get(name.lower(), True), sub))
    for scope, folder in startup_folders(h):
        state = _approved(h, HKCU if scope == "user" else HKLM, "StartupFolder")
        for f in h.listdir(folder):
            if f.lower() == "desktop.ini":
                continue
            p = ntpath.join(folder, f)
            items.append(_item(h, "folder", f, scope, p, f'"{p}"', state.get(f.lower(), True), "StartupFolder"))
    try:
        tasks = h.ps(_TASKS_PS, 45)
    except Unreadable:
        missing.append("scheduled tasks")
        tasks = None
    for t in as_list(tasks):
        if not isinstance(t, dict) or not t.get("name"):
            continue
        cmd = "; ".join(str(x) for x in as_list(t.get("exec")) if x)
        full = f"{t.get('path') or chr(92)}{t['name']}"
        # state 1 = Disabled in the TaskState enum
        items.append(_item(h, "task", str(t["name"]), "system", full, cmd, _int(t.get("state")) != 1))
    return items, missing


def _set_approved(item: dict, on: bool, h: Host) -> str:
    if item["scope"] != "user" or not item.get("approved"):
        if item["kind"] == "task":
            verb = "/enable" if on else "/disable"
            return f"scheduled task: run `schtasks /change /tn \"{item['path']}\" {verb}` yourself"
        if item["kind"] == "run-once":
            return "a run-once entry removes itself at the next sign-in: nothing to change"
        return "machine-wide item: use Task Manager > Startup apps (aegis changes only your own items)"
    # Task Manager's own format: a flag dword, then (when off) the FILETIME of the change.
    stamp = b"\0" * 8 if on else int((h.now + 11644473600) * 10_000_000).to_bytes(8, "little")
    try:
        h.registry.set_binary(HKCU, f"{_APPROVED}\\{item['approved']}", item["id"],
                              bytes([2 if on else 3, 0, 0, 0]) + stamp)
    except Unreadable as e:
        return f"failed: {e}"
    return (f"enabled {item['id']}" if on else
            f"disabled {item['id']} (undo: `aegis startup --enable \"{item['id']}\"` or Task Manager)")


def disable_item(item: dict, h: Host | None = None) -> str:
    return _set_approved(item, False, h or Host())


def enable_item(item: dict, h: Host | None = None) -> str:
    return _set_approved(item, True, h or Host())


def run_startup(list_items=False, disable=None, enable=None, delete=None, broken=False, audit=False,
                force_yes=False, h: Host | None = None):
    from rich.markup import escape
    from rich.table import Table
    from .utils import confirm_action, console
    h = h or Host()
    if delete:
        console.print("[yellow]On Windows, aegis only disables startup items (reversible): use --disable.[/]")
        return
    items, missing = startup_items(h)

    def note():
        if missing:
            console.print(f"[yellow]Could not read: {escape(', '.join(missing))}[/]")

    if disable or enable:
        ident = disable or enable
        found = _find_item(items, ident)
        if len(found) != 1:
            console.print(f"[yellow]{len(found)} item(s) match {escape(repr(ident))}: be more specific[/]")
            for x in found[:10]:
                console.print(f"  {x['id']} ({x['kind']}, {x['scope']})", markup=False)
            note()
            return
        it = found[0]
        if disable and not confirm_action(f"Disable {escape(it['id'])} ({it['kind']}, {it['scope']})?",
                                          force_yes=force_yes):
            return
        console.print((disable_item if disable else enable_item)(it, h), markup=False)
        return
    if broken or audit:
        rows = [x for x in items if x["broken" if broken else "suspicious"]]
        console.print(f"[bold]{len(rows)} {'broken' if broken else 'suspicious'} startup item(s)[/]")
        for x in rows:
            console.print(f"  {x['id']} ({x['kind']}, {x['scope']}): "
                          + ("program not found: " if broken else "") + x["exec"], markup=False)
        note()
        return
    t = Table(title=f"Startup items ({len(items)})")
    for c in ("Item", "Kind", "Scope", "State"):
        t.add_column(c, overflow="fold")
    for x in items:
        t.add_row(escape(x["id"]), x["kind"], x["scope"],
                  ("on" if x["enabled"] else "off") + (" (broken)" if x["broken"] else ""))
    console.print(t)
    note()


# ── uninstall ─────────────────────────────────────────────────────────────

_GUID = re.compile(r"^\{[0-9A-Fa-f]{8}(-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12}\}$")


def installed_apps(h: Host | None = None) -> tuple[list[dict], list[str]]:
    """(programs of "Installed apps", sources that could not be read)."""
    h = h or Host()
    out, missing, seen = [], [], set()
    for hive, base, scope in ((HKLM, _CV + "\\Uninstall", "system"), (HKLM, _CV32 + "\\Uninstall", "system"),
                              (HKCU, _CV + "\\Uninstall", "user")):
        try:
            keys = h.registry.subkeys(hive, base)
        except Unreadable:
            missing.append(f"{hive}\\{base}")
            continue
        for k in keys:
            try:
                v = h.registry.values(hive, f"{base}\\{k}") or {}
            except Unreadable:
                continue
            name = str(v.get("DisplayName") or "").strip()
            # what Settings hides too: components, updates of another product
            if not name or _int(v.get("SystemComponent")) == 1 or v.get("ParentKeyName") or v.get("ReleaseType"):
                continue
            ident = (name.lower(), str(v.get("DisplayVersion") or ""), scope)
            if ident in seen:
                continue
            seen.add(ident)
            msi = k if _int(v.get("WindowsInstaller")) == 1 and _GUID.match(k) else ""
            out.append({"id": k, "name": name, "version": str(v.get("DisplayVersion") or ""),
                        "publisher": str(v.get("Publisher") or ""), "scope": scope, "msi": msi,
                        "size": (_int(v.get("EstimatedSize")) or 0) * 1024,
                        "command": str(v.get("UninstallString") or "")})
    return sorted(out, key=lambda a: a["name"].lower()), missing


def uninstall_command(app: dict, h: Host) -> tuple[str, str] | None:
    """(program, arguments) to start, or None when it cannot be started safely:
    only msiexec or an existing program at an absolute local path qualifies."""
    msiexec = system_exe("msiexec.exe")
    if app["msi"]:
        return msiexec, f"/x {app['msi']}"
    exe, args = split_command(h, app["command"])
    if ntpath.basename(exe).lower() in ("msiexec", "msiexec.exe"):
        return msiexec, args
    if not re.match(r"^[A-Za-z]:[\\/]", exe) or not exe.lower().endswith(".exe") or not h.exists(exe):
        return None
    return exe, args


def leftovers(app: dict, h: Host) -> list[str]:
    name = app["name"]
    if re.search(r'[\\/:*?"<>|]', name) or name.strip(". ") == "":
        return []
    out = []
    for var in ("APPDATA", "LOCALAPPDATA", "PROGRAMDATA"):
        if h.env.get(var):
            p = ntpath.join(h.env[var], name)
            if h.exists(p):
                out.append(p)
    return out


def run_uninstaller(app_name=None, scan_only=False, list_apps=False, h: Host | None = None):
    from rich.markup import escape
    from rich.table import Table
    from .utils import confirm_action, console, format_size, log_action
    h = h or Host()
    apps, missing = installed_apps(h)
    if missing:
        console.print(f"[yellow]Could not read: {escape(', '.join(missing))}[/]")
    if list_apps or not app_name:
        t = Table(title=f"Installed apps ({len(apps)})")
        for c in ("Name", "Version", "Publisher", "Size", "Scope"):
            t.add_column(c, overflow="fold")
        for a in apps:
            t.add_row(escape(a["name"]), escape(a["version"]), escape(a["publisher"]),
                      format_size(a["size"]) if a["size"] else "?", a["scope"])
        console.print(t)
        return
    q = app_name.lower()
    found = [a for a in apps if q in (a["name"].lower(), a["id"].lower())] or [a for a in apps if q in a["name"].lower()]
    if len(found) != 1:
        console.print(f"[yellow]{len(found)} install(s) match {escape(repr(app_name))}[/]")
        for a in found[:10]:
            console.print(f"  {a['name']} {a['version']} ({a['scope']})", markup=False)
        return
    a = found[0]
    console.print(f"[bold]{escape(a['name'])}[/] {escape(a['version'])} ({a['scope']})")
    for p in leftovers(a, h):
        console.print(f"  data folder (never removed by aegis, review it yourself): {p}", markup=False)
    cmd = uninstall_command(a, h)
    if cmd is None:
        console.print("  aegis will not start this uninstaller (missing, or not a plain local program). "
                      "Use Settings > Apps > Installed apps.")
        if a["command"]:
            console.print(f"  registered command: {a['command']}", markup=False)
        return
    console.print(f"  uninstaller: {cmd[0]} {cmd[1]}", markup=False)
    if scan_only:
        return
    # On purpose without force_yes: this starts a third-party program that removes things for good.
    if not confirm_action(f"Start the uninstaller of {escape(a['name'])}?"):
        return
    try:
        h.launch(*cmd)
    except OSError as e:
        console.print(f"  failed to start: {e}", markup=False)
        return
    log_action("uninstall", a["name"])
    console.print("  started: follow its own window to finish.")


# ── health ────────────────────────────────────────────────────────────────

_DISKS_PS = (
    "$d=@(Get-CimInstance -Namespace root/Microsoft/Windows/Storage -ClassName MSFT_PhysicalDisk|ForEach-Object{"
    "[pscustomobject]@{name=$_.FriendlyName;health=[int]$_.CimInstanceProperties['HealthStatus'].Value}});"
    "ConvertTo-Json -Depth 3 -Compress -InputObject $d"
)


def _fixed_volumes() -> list[tuple[str, int, int]]:
    """(drive, total, free) of the mounted fixed drives."""
    import psutil
    out = []
    for p in psutil.disk_partitions(all=False):
        if "fixed" not in p.opts or not p.fstype:
            continue
        try:
            u = psutil.disk_usage(p.mountpoint)
        except OSError:   # a locked BitLocker volume
            continue
        out.append((p.mountpoint, u.total, u.free))
    return out


def health_checks(h: Host | None = None, volumes=None) -> list[dict]:
    """The Windows rows appended to `aegis health` ("unknown" rows are not scored)."""
    h = h or Host()
    rows = []

    def row(name, status, detail, hint="", value=None):
        rows.append({"name": name, "status": status, "detail": detail, "fix_hint": hint, "value": value})

    try:
        reboot = pending_reboot(h)
        row("Pending Restart", "warn" if reboot else "pass",
            "a restart is needed to finish an update" if reboot else "none", "Restart Windows", int(reboot))
    except Unreadable:
        row("Pending Restart", "unknown", "could not check")
    try:
        disks = [d for d in as_list(h.ps(_DISKS_PS, 30)) if isinstance(d, dict)]
        # MSFT_PhysicalDisk.HealthStatus: 0 healthy, 1 warning, 2 unhealthy, 5 unknown
        bad = [d for d in disks if _int(d.get("health")) in (1, 2)]
        if not any(_int(d.get("health")) in (0, 1, 2) for d in disks):
            row("Drive Health", "unknown", "could not check")
        else:
            row("Drive Health", "fail" if any(_int(d["health"]) == 2 for d in bad) else "warn" if bad else "pass",
                ", ".join(f"{d.get('name') or '?'} reports a problem" for d in bad) or f"{len(disks)} drive(s) healthy",
                "Back up this drive now, then replace it", len(bad))
    except Unreadable:
        row("Drive Health", "unknown", "could not check")
    items, missing = startup_items(h)
    n = sum(1 for x in items if x["broken"] and x["enabled"])
    row("Broken Startup Items", "fail" if n > 3 else "warn" if n else "unknown" if missing else "pass",
        f"{n} broken item(s)" + (f" (could not read: {', '.join(missing)})" if missing else ""),
        "Run `aegis startup --broken` to review", n)
    sysd = (h.env.get("SYSTEMDRIVE") or "C:").upper()
    for drive, total, free in (volumes if volumes is not None else _fixed_volumes()):
        if not total or drive.upper().startswith(sysd):   # the system drive has its own row
            continue
        gb, pct = free / 1024 ** 3, 100.0 * free / total
        row(f"Disk Free {drive}", "fail" if gb < 2 or pct < 5 else "warn" if gb < 10 or pct < 15 else "pass",
            f"{gb:.1f} GB free ({100 - pct:.0f}% used)", f"Run `aegis bigfiles {drive}`", gb)
    return rows


# ── clean: the folders that hold only disposable files ────────────────────

def crash_dirs(h: Host | None = None) -> list[tuple[str, str]]:
    h = h or Host()
    local = h.env.get("LOCALAPPDATA")
    if not local:
        return []
    return [(name, p) for name, p in (
        ("Crash Dumps", ntpath.join(local, "CrashDumps")),
        ("Windows Error Reports", ntpath.join(local, "Microsoft\\Windows\\WER\\ReportArchive")),
        ("Windows Error Reports (queued)", ntpath.join(local, "Microsoft\\Windows\\WER\\ReportQueue")),
    ) if h.exists(p)]


BROWSER_EXES = {"chrome": ["chrome.exe"], "edge": ["msedge.exe"], "brave": ["brave.exe"], "vivaldi": ["vivaldi.exe"],
                "chromium": ["chrome.exe"], "opera": ["opera.exe"], "firefox": ["firefox.exe"]}
# Chromium "User Data" roots, under %LOCALAPPDATA%
_CHROMIUM = {"chrome": "Google\\Chrome\\User Data", "edge": "Microsoft\\Edge\\User Data",
             "brave": "BraveSoftware\\Brave-Browser\\User Data", "vivaldi": "Vivaldi\\User Data",
             "chromium": "Chromium\\User Data"}
# Exact folder names, never a search: cookies (Network/Cookies), logins, history,
# local storage and service workers sit right next to these.
_PROFILE_CACHES = ("Cache", "Code Cache", "GPUCache", "DawnCache", "DawnGraphiteCache", "DawnWebGPUCache")
_ROOT_CACHES = ("ShaderCache", "GrShaderCache", "GraphiteDawnCache", "Crashpad\\reports")
_PROFILE = re.compile(r"^(Default|Guest Profile|Profile \d+)$")


def browser_cache_dirs(h: Host | None = None, names=None) -> list[tuple[str, str]]:
    """[(browser, cache folder)] of every profile."""
    h = h or Host()
    local = h.env.get("LOCALAPPDATA")
    if not local:
        return []
    cands = []
    for b, rel in _CHROMIUM.items():
        root = ntpath.join(local, rel)
        cands += [(b, ntpath.join(root, c)) for c in _ROOT_CACHES]
        cands += [(b, ntpath.join(root, p, c)) for p in h.listdir(root) if _PROFILE.match(p) for c in _PROFILE_CACHES]
    # Opera and Firefox keep the caches in Local and the profile itself (cookies, logins) in Roaming.
    cands += [("opera", ntpath.join(local, "Opera Software", s, c))
              for s in ("Opera Stable", "Opera GX Stable") for c in _PROFILE_CACHES]
    fx = ntpath.join(local, "Mozilla\\Firefox\\Profiles")
    cands += [("firefox", ntpath.join(fx, p, c)) for p in h.listdir(fx) for c in ("cache2", "startupCache")]
    return [(b, p) for b, p in cands if (names is None or b in names) and h.exists(p)]


# ── what a clean looks at besides caches ─────────────────────────────────

def recycle_bin() -> tuple[int, int]:
    """(bytes, items) in the Recycle Bin of every drive."""
    import ctypes

    class Info(ctypes.Structure):
        _pack_ = 1 if ctypes.sizeof(ctypes.c_void_p) == 4 else 8
        _fields_ = [("cbSize", ctypes.c_uint32), ("size", ctypes.c_int64), ("items", ctypes.c_int64)]
    info = Info()
    info.cbSize = ctypes.sizeof(info)
    try:
        if ctypes.windll.shell32.SHQueryRecycleBinW(None, ctypes.byref(info)) != 0:
            return 0, 0
    except (AttributeError, OSError):
        return 0, 0
    return info.size, info.items


def shortcut_target(data: bytes) -> str | None:
    """The program a .lnk file points to, when it is a plain path on a fixed
    disk ([MS-SHLLINK]). None for everything else: network, USB, Store
    applications, Control Panel, installer ("advertised") shortcuts."""
    import struct
    try:
        size, flags = struct.unpack_from("<I", data)[0], struct.unpack_from("<I", data, 20)[0]
        if size != 0x4C or not flags & 0x2 or flags & 0x1000:     # no LinkInfo, or advertised by an installer
            return None
        at = 0x4C
        if flags & 0x1:
            at += 2 + struct.unpack_from("<H", data, at)[0]
        _, header, info, volume, base = struct.unpack_from("<5I", data, at)
        if not info & 0x1 or struct.unpack_from("<I", data, at + volume + 4)[0] != 3:      # DRIVE_FIXED
            return None
        if header >= 0x24:
            start = at + struct.unpack_from("<I", data, at + 0x1C)[0]
            end = start
            while data[end:end + 2] not in (b"\0\0", b"", b"\0"):
                end += 2
            path = data[start:end].decode("utf-16-le")
        else:
            start = at + base
            raw = data[start:data.index(b"\0", start)]
            path = raw.decode("ascii")          # another code page: not guessed
    except (struct.error, ValueError, IndexError):
        return None
    return path if re.match(r"^[A-Za-z]:\\.", path) else None


def shortcut_folders(h: Host) -> list[str]:
    """This user's Start menu and desktop (a OneDrive desktop included)."""
    out = []
    if h.env.get("APPDATA"):
        out.append(ntpath.join(h.env["APPDATA"], "Microsoft\\Windows\\Start Menu\\Programs"))
    out += [ntpath.join(h.env[k], "Desktop") for k in ("USERPROFILE", "ONEDRIVE") if h.env.get(k)]
    return [p for p in out if h.exists(p)]


def broken_shortcuts(h: Host | None = None, folders=None) -> list[str]:
    """Shortcuts whose target is gone from a fixed disk that is still there."""
    h, out = h or Host(), []
    for top in folders or shortcut_folders(h):
        for root, _dirs, files in os.walk(top):
            for f in files:
                p = os.path.join(root, f)
                if not f.lower().endswith(".lnk"):
                    continue
                try:
                    if os.path.getsize(p) > 1 << 20:
                        continue
                    with open(p, "rb") as fh:
                        target = shortcut_target(fh.read())
                except OSError:
                    continue
                if target and h.exists(target[:3]) and not h.exists(target) and _really_absent(target):
                    out.append(p)
    return sorted(out)


def _really_absent(path: str) -> bool:
    """exists() is also False when access is refused: only "not found" counts."""
    try:
        os.stat(path)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return False
