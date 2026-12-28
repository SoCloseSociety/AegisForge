"""Windows security audit for AegisForge (`aegis security` on Windows).

Read-only, always: there is no ``--apply`` here. Same structure as
linux_security: every check reads the machine through a ``Host`` object, so the
whole audit runs against fakes in the tests, on any OS.

Sources, in order of preference:
  1. the registry (winreg, 64-bit view): fast, unprivileged, never translated;
  2. PowerShell with a timeout, and only for values that exist nowhere else
     (Defender's live state, BitLocker, Windows Update). Results come back as
     JSON numbers, booleans, GUIDs and dates -- never as display text, which
     changes with the Windows language.

A source that cannot be read raises ``Unreadable`` and the check becomes
``unknown``: shown as N/A, costing no points, and missing from ``coverage``.
"""
from __future__ import annotations

import json
import os
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

# The check shape, the scoring and the port table are shared with the Linux audit.
from .linux_security import STATUS_ORDER, SUSPICIOUS_PORTS, _chk, score
from .platform_compat import no_window, powershell_exe

HKLM, HKCU = "HKLM", "HKCU"


class Unreadable(Exception):
    """The source exists on Windows but could not be read (rights, timeout, policy)."""


# ── What the audit reads (injectable) ─────────────────────────────────────

class Registry:
    """winreg behind three calls. An absent key or value is ``None`` / empty; a
    refused one raises ``Unreadable`` -- the two must never be confused."""

    def __init__(self):
        try:
            import winreg
        except ImportError:
            winreg = None
        self._w = winreg

    def _open(self, hive: str, path: str, write: bool = False):
        w = self._w
        if w is None:
            raise Unreadable("no registry on this system")
        root = {HKLM: w.HKEY_LOCAL_MACHINE, HKCU: w.HKEY_CURRENT_USER}[hive]
        # The 64-bit view, whatever the interpreter: a 32-bit Python is otherwise
        # redirected to WOW6432Node and reads other values.
        access = (w.KEY_SET_VALUE if write else w.KEY_READ) | w.KEY_WOW64_64KEY
        try:
            if write:
                return w.CreateKeyEx(root, path, 0, access)
            return w.OpenKey(root, path, 0, access)
        except FileNotFoundError:
            return None
        except OSError as e:
            raise Unreadable(f"{hive}\\{path}: {e}") from e

    def values(self, hive: str, path: str) -> dict | None:
        """{name: value}, or None when the key does not exist."""
        k = self._open(hive, path)
        if k is None:
            return None
        out = {}
        with k:
            try:
                n = self._w.QueryInfoKey(k)[1]
                for i in range(n):
                    name, val, _type = self._w.EnumValue(k, i)
                    out[name] = val
            except OSError as e:
                raise Unreadable(f"{hive}\\{path}: {e}") from e
        return out

    def subkeys(self, hive: str, path: str) -> list[str]:
        k = self._open(hive, path)
        if k is None:
            return []
        with k:
            try:
                return [self._w.EnumKey(k, i) for i in range(self._w.QueryInfoKey(k)[0])]
            except OSError as e:
                raise Unreadable(f"{hive}\\{path}: {e}") from e

    def set_binary(self, hive: str, path: str, name: str, data: bytes) -> None:
        with self._open(hive, path, write=True) as k:
            try:
                self._w.SetValueEx(k, name, 0, self._w.REG_BINARY, data)
            except OSError as e:
                raise Unreadable(f"{hive}\\{path}: {e}") from e


def _is_admin() -> bool:
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _psutil_listeners() -> list[dict]:
    import psutil
    names, out = {}, []
    try:
        conns = psutil.net_connections(kind="inet")
    except (psutil.Error, OSError) as e:
        raise Unreadable(f"connections: {e}") from e
    for c in conns:
        udp = c.type == 2   # SOCK_DGRAM
        if not c.laddr or (not udp and c.status != psutil.CONN_LISTEN) or (udp and c.raddr):
            continue
        if c.pid not in names:
            try:
                names[c.pid] = psutil.Process(c.pid).name() if c.pid else ""
            except (psutil.Error, OSError):
                names[c.pid] = ""
        out.append({"proto": "udp" if udp else "tcp", "addr": c.laddr.ip, "port": c.laddr.port,
                    "pid": c.pid, "process": names[c.pid]})
    return out


class Host:
    """The machine as the audit sees it. Defaults are the real one."""

    def __init__(self, registry=None, ps=None, listeners=None, env=None, admin=None,
                 exists=None, listdir=None, launch=None, now=None):
        self.registry = registry if registry is not None else Registry()
        self._ps = ps
        self._listeners = listeners
        # Windows environment names are case-insensitive
        self.env = {k.upper(): v for k, v in (os.environ if env is None else env).items()}
        self._admin = admin
        self._exists = exists or os.path.exists
        self._listdir = listdir or os.listdir
        self._launch = launch
        self.now = now if now is not None else time.time()

    # registry
    def reg(self, hive: str, path: str, name: str):
        """One value, or None when the key or the value is absent."""
        vals = self.registry.values(hive, path)
        if vals is None:
            return None
        low = name.lower()
        return next((v for k, v in vals.items() if k.lower() == low), None)

    def key_exists(self, hive: str, path: str) -> bool:
        return self.registry.values(hive, path) is not None

    # PowerShell
    def ps(self, script: str, timeout: float = 30):
        """Run a read-only script that ends in ConvertTo-Json -> the parsed value."""
        if self._ps is not None:
            return self._ps(script)
        full = ("$ErrorActionPreference='Stop';$ProgressPreference='SilentlyContinue';"
                "try{[Console]::OutputEncoding=[Text.Encoding]::UTF8}catch{};" + script)
        try:
            r = subprocess.run([powershell_exe(), "-NoProfile", "-NonInteractive", "-Command", full],
                               capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL, **no_window())
        except subprocess.TimeoutExpired as e:
            raise Unreadable("PowerShell timed out") from e
        except OSError as e:
            raise Unreadable(f"PowerShell: {e}") from e
        text = r.stdout.decode("utf-8", "replace").lstrip("\ufeff").strip()
        if r.returncode != 0:
            raise Unreadable(f"PowerShell exit {r.returncode}")
        if not text:
            return None
        try:
            return json.loads(text)
        except ValueError as e:
            raise Unreadable("PowerShell gave no JSON") from e

    def listeners(self) -> list[dict]:
        return self._listeners() if self._listeners is not None else _psutil_listeners()

    @property
    def admin(self) -> bool:
        return _is_admin() if self._admin is None else self._admin

    # files (Windows paths; the tests answer from a dict)
    def exists(self, path: str) -> bool:
        try:
            return bool(self._exists(path))
        except (OSError, ValueError):
            return False

    def listdir(self, path: str) -> list[str]:
        try:
            return sorted(self._listdir(path))
        except OSError:
            return []

    def launch(self, exe: str, args: str) -> None:
        """ShellExecute: the only call that lets an uninstaller ask for elevation."""
        if self._launch is not None:
            self._launch(exe, args)
            return
        os.startfile(exe, "open", args)   # type: ignore[attr-defined]


def as_list(v) -> list:
    """ConvertTo-Json unwraps a one-element array and drops an empty one."""
    return [] if v is None else v if isinstance(v, list) else [v]


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


# ── 1. Antivirus (Defender, or the product registered in its place) ───────

_CENTER_PS = (
    "$m=$null;$a=$null;$f=$null;"
    "try{$m=Get-MpComputerStatus|Select-Object RealTimeProtectionEnabled,IsTamperProtected,"
    "AntivirusSignatureAge}catch{};"
    "try{$a=@(Get-CimInstance -Namespace root/SecurityCenter2 -ClassName AntiVirusProduct|"
    "Select-Object displayName,productState)}catch{};"
    "try{$f=@(Get-CimInstance -Namespace root/SecurityCenter2 -ClassName FirewallProduct|"
    "Select-Object displayName,productState)}catch{};"
    "ConvertTo-Json -Depth 4 -Compress -InputObject @{mp=$m;av=$a;fw=$f}"
)
_DEFENDER = "SOFTWARE\\Microsoft\\Windows Defender"
_DEFENDER_POLICY = "SOFTWARE\\Policies\\Microsoft\\Windows Defender"


def product_enabled(state) -> bool:
    """Security Center's productState: bits 12-15 are 1 when the product is on."""
    n = _int(state)
    return n is not None and (n >> 12) & 0xF == 1


def _active_third_party(rows) -> list[str]:
    """Products other than Defender that report themselves on."""
    return [str(r.get("displayName") or "?") for r in as_list(rows) if isinstance(r, dict)
            and product_enabled(r.get("productState")) and "defender" not in str(r.get("displayName") or "").lower()]


def _try_reg(h: Host, *args):
    try:
        return h.reg(*args)
    except Unreadable:
        return None


def check_defender(h: Host, center: dict | None) -> dict:
    name, cid, w = "Antivirus (real-time)", "defender", 20
    hint = "Windows Security > Virus & threat protection > turn Real-time protection on"
    center = center or {}
    mp = center.get("mp") if isinstance(center.get("mp"), dict) else {}
    others = _active_third_party(center.get("av"))
    rtp = mp.get("RealTimeProtectionEnabled")
    if rtp is True:
        age, notes, st = _int(mp.get("AntivirusSignatureAge")), [], "pass"
        if age is not None and age > 7:
            st = "warn"
            notes.append(f"signatures are {age} days old")
            hint = "Windows Security > Virus & threat protection > Check for updates"
        if mp.get("IsTamperProtected") is False:
            notes.append("tamper protection is off")
        return _chk(cid, name, st, "; ".join(["Microsoft Defender is on"] + notes), hint if st != "pass" else "",
                    weight=w, source="Get-MpComputerStatus")
    if others:
        return _chk(cid, name, "pass", f"{', '.join(others)} is on", weight=w, source="SecurityCenter2")
    if rtp is False:
        if center.get("av") is None:   # Windows Server has no Security Center
            return _chk(cid, name, "warn", "Defender real-time protection is off; other products could not be listed",
                        hint, weight=w, source="Get-MpComputerStatus")
        return _chk(cid, name, "fail", "real-time protection is OFF and no other antivirus is active", hint,
                    weight=w, source="Get-MpComputerStatus")
    # No live answer. The registry can prove "off", never "on".
    off = (_int(_try_reg(h, HKLM, _DEFENDER_POLICY, "DisableAntiSpyware")) == 1
           or _int(_try_reg(h, HKLM, _DEFENDER_POLICY + "\\Real-Time Protection", "DisableRealtimeMonitoring")) == 1
           or _int(_try_reg(h, HKLM, _DEFENDER + "\\Real-Time Protection", "DisableRealtimeMonitoring")) == 1)
    if off and center.get("av") is not None:
        return _chk(cid, name, "fail", "Defender is disabled in the registry and no other antivirus is active", hint,
                    weight=w, source="registry")
    return _chk(cid, name, "unknown", "could not read the antivirus state", weight=w)


# ── 2. Firewall profiles ──────────────────────────────────────────────────

_FW = "SYSTEM\\CurrentControlSet\\Services\\SharedAccess\\Parameters\\FirewallPolicy\\"
_FW_POLICY = "SOFTWARE\\Policies\\Microsoft\\WindowsFirewall\\"
# registry name -> what the Windows UI calls it
_PROFILES = (("DomainProfile", "Domain"), ("StandardProfile", "Private"), ("PublicProfile", "Public"))


def firewall_profiles(h: Host) -> dict[str, dict]:
    """{"Public": {"on": bool|None, "inbound_block": bool}}; a policy wins over the local value."""
    out = {}
    for key, label in _PROFILES:
        vals = []
        for value in ("EnableFirewall", "DefaultInboundAction"):
            v = _int(h.reg(HKLM, _FW_POLICY + key, value))
            vals.append(v if v is not None else _int(h.reg(HKLM, _FW + key, value)))
        out[label] = {"on": None if vals[0] is None else vals[0] != 0,
                      "inbound_block": vals[1] != 0}   # absent = Windows' default, block
    return out


def check_firewall(h: Host, center: dict | None) -> dict:
    name, cid, w = "Firewall", "firewall", 15
    hint = "Windows Security > Firewall & network protection > turn every profile on"
    profs = firewall_profiles(h)
    start = _int(h.reg(HKLM, "SYSTEM\\CurrentControlSet\\Services\\MpsSvc", "Start"))
    items = [f"{p}: " + ("could not read" if v["on"] is None else "OFF" if not v["on"] else
                         "on" if v["inbound_block"] else "on, but inbound connections are allowed by default")
             for p, v in profs.items()]
    off = [p for p, v in profs.items() if v["on"] is False]
    if start == 4 or off:
        other = _active_third_party((center or {}).get("fw"))
        if other:
            return _chk(cid, name, "pass", f"managed by {', '.join(other)}", items=items, weight=w,
                        source="SecurityCenter2")
        detail = "the firewall service is disabled" if start == 4 else f"OFF for: {', '.join(off)}"
        return _chk(cid, name, "fail", detail, hint, items, w, "registry")
    if any(v["on"] is None for v in profs.values()):
        return _chk(cid, name, "unknown", "could not read every firewall profile", items=items, weight=w)
    loose = [p for p, v in profs.items() if not v["inbound_block"]]
    if loose:
        return _chk(cid, name, "warn", f"inbound allowed by default for: {', '.join(loose)}",
                    "wf.msc > Properties > Inbound connections: Block (default)", items, w, "registry")
    return _chk(cid, name, "pass", "on for Domain, Private and Public; inbound blocked by default", items=items,
                weight=w, source="registry")


# ── 3. Disk encryption ────────────────────────────────────────────────────

# Get-BitLockerVolume needs an administrator; the shell property behind the
# padlock icon does not, and it is a number.
_BITLOCKER_PS = (
    "$s=New-Object -ComObject Shell.Application;$r=@{};"
    "[IO.DriveInfo]::GetDrives()|Where-Object{$_.DriveType -eq [IO.DriveType]::Fixed -and $_.IsReady}|ForEach-Object{"
    "$d=$_.Name.Substring(0,2);$v=$null;"
    "try{$v=$s.NameSpace($d+'\\').Self.ExtendedProperty('System.Volume.BitLockerProtection')}catch{};$r[$d]=$v};"
    "ConvertTo-Json -Compress -InputObject $r"
)
_BITLOCKER = {1: ("on", True), 2: ("off", False), 3: ("encrypting now", True), 4: ("decrypting", False),
              5: ("suspended (the key is stored in clear)", False), 6: ("on, locked", True),
              8: ("waiting for activation (the key is stored in clear)", False)}


def check_encryption(h: Host, volumes: dict | None) -> dict:
    name, cid, w = "Disk Encryption", "encryption", 10
    sysd = (h.env.get("SYSTEMDRIVE") or "C:").upper()
    vols = {str(k).upper(): _BITLOCKER.get(_int(v)) for k, v in (volumes or {}).items()}
    items = [f"{d} {st[0] if st else 'could not read'}" for d, st in sorted(vols.items())]
    if not vols.get(sysd):
        return _chk(cid, name, "unknown", f"could not read the BitLocker state of {sysd}", items=items, weight=w)
    bare = [d for d, st in sorted(vols.items()) if st and not st[1]]
    if bare:
        return _chk(cid, name, "warn", "; ".join(f"{d} {vols[d][0]}" for d in bare),
                    "Settings > Privacy & security > Device encryption (Home) or BitLocker (Pro); "
                    "save the recovery key first", items, w, "shell")
    return _chk(cid, name, "pass", f"BitLocker is on for {', '.join(d for d, st in sorted(vols.items()) if st)}",
                items=items, weight=w, source="shell")


# ── 4. UAC ────────────────────────────────────────────────────────────────

def check_uac(h: Host) -> dict:
    name, cid, w = "User Account Control", "uac", 10
    path = "SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Policies\\System"
    hint = "Search 'User Account Control settings' and set at least the default level"
    lua = _int(h.reg(HKLM, path, "EnableLUA"))
    if lua is None:
        return _chk(cid, name, "unknown", "could not read EnableLUA", weight=w)
    if lua == 0:
        return _chk(cid, name, "fail", "OFF: every program of an administrator runs with full rights", hint,
                    weight=w, source="registry")
    if _int(h.reg(HKLM, path, "ConsentPromptBehaviorAdmin")) == 0:
        return _chk(cid, name, "fail", "set to 'never notify': programs elevate silently", hint, weight=w,
                    source="registry")
    if _int(h.reg(HKLM, path, "PromptOnSecureDesktop")) == 0:
        return _chk(cid, name, "warn", "on, but the prompt is not shown on the secure desktop", hint, weight=w,
                    source="registry")
    return _chk(cid, name, "pass", "on", weight=w, source="registry")


# ── 5. Updates + pending restart ──────────────────────────────────────────

# Online=$false searches the list Windows already downloaded: no network, no
# waiting. 0fa1201d-... is the "Security Updates" category, whatever the language.
_UPDATES_PS = (
    "$i=$null;$t=$null;$s=$null;"
    "try{$d=(New-Object -ComObject Microsoft.Update.AutoUpdate).Results.LastInstallationSuccessDate;"
    "if($d){$i=[int64](([datetime]$d)-[datetime]'1970-01-01').TotalSeconds}}catch{};"
    "try{$q=(New-Object -ComObject Microsoft.Update.Session).CreateUpdateSearcher();$q.Online=$false;"
    "$u=@($q.Search('IsInstalled=0 and IsHidden=0').Updates);$t=$u.Count;"
    "$s=@($u|Where-Object{@($_.Categories|ForEach-Object{$_.CategoryID}) -contains "
    "'0fa1201d-4330-4fa8-8ae9-b877473b6441'}).Count}catch{};"
    "ConvertTo-Json -Compress -InputObject @{installed=$i;pending=$t;security=$s}"
)
_WU = "SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\WindowsUpdate\\Auto Update"
_CBS = "SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Component Based Servicing"


def pending_reboot(h: Host) -> bool:
    return h.key_exists(HKLM, _CBS + "\\RebootPending") or h.key_exists(HKLM, _WU + "\\RebootRequired")


def _pause_end(h: Host) -> float | None:
    """When a "pause updates" set by the user ends (epoch), or None."""
    import calendar
    raw = _try_reg(h, HKLM, "SOFTWARE\\Microsoft\\WindowsUpdate\\UX\\Settings", "PauseUpdatesExpiryTime")
    try:
        return calendar.timegm(time.strptime(str(raw)[:19], "%Y-%m-%dT%H:%M:%S"))
    except ValueError:
        return None


def check_updates(h: Host, wu: dict | None) -> dict:
    name, cid, w = "Windows Update", "updates", 15
    hint = "Settings > Windows Update > Check for updates"
    auto_off = (_int(h.reg(HKLM, "SOFTWARE\\Policies\\Microsoft\\Windows\\WindowsUpdate\\AU", "NoAutoUpdate")) == 1
                or _int(h.reg(HKLM, "SYSTEM\\CurrentControlSet\\Services\\wuauserv", "Start")) == 4)
    reboot = pending_reboot(h)
    wu = wu or {}
    installed, pending, sec = (_int(wu.get(k)) for k in ("installed", "pending", "security"))
    problems, notes = [], []
    if auto_off:
        problems.append("automatic updates are OFF")
    if sec:
        problems.append(f"{sec} security update(s) waiting")
    elif pending:
        notes.append(f"{pending} other update(s) waiting")
    if reboot:
        problems.append("a restart is needed to finish an update")
    end = _pause_end(h)
    if end and end > h.now:
        problems.append(f"updates are paused until {time.strftime('%Y-%m-%d', time.gmtime(end))}")
    if installed and installed > 0:   # COM's "never" is a date in 1899
        days = int((h.now - installed) // 86400)
        (problems if days > 45 else notes).append(f"last update installed {max(0, days)} day(s) ago")
    if pending is None:
        notes.append("the waiting list could not be read")
    st = "fail" if auto_off and sec else "warn" if problems else "pass"
    if st == "pass" and pending is None:   # nothing wrong found, but the main question was not answered
        st = "unknown"
    return _chk(cid, name, st, "; ".join(problems + notes) or "up to date", hint if problems else "", weight=w,
                source="registry + Windows Update")


# ── 6. Remote Desktop, SMBv1 ──────────────────────────────────────────────

def check_rdp(h: Host) -> dict:
    name, cid, w = "Remote Desktop", "rdp", 10
    pol, base = "SOFTWARE\\Policies\\Microsoft\\Windows NT\\Terminal Services", \
        "SYSTEM\\CurrentControlSet\\Control\\Terminal Server"
    deny = _int(h.reg(HKLM, pol, "fDenyTSConnections"))
    if deny is None:
        deny = _int(h.reg(HKLM, base, "fDenyTSConnections"))
    if deny is None:
        return _chk(cid, name, "unknown", "could not read fDenyTSConnections", weight=w)
    if deny != 0:
        return _chk(cid, name, "pass", "off", weight=w, source="registry")
    tcp = base + "\\WinStations\\RDP-Tcp"
    nla = _int(h.reg(HKLM, pol, "UserAuthentication"))
    if nla is None:
        nla = _int(h.reg(HKLM, tcp, "UserAuthentication"))
    port = _int(h.reg(HKLM, tcp, "PortNumber")) or 3389
    if nla == 0:
        return _chk(cid, name, "fail", f"on (port {port}) WITHOUT Network Level Authentication",
                    "Settings > System > Remote Desktop: require Network Level Authentication, or turn it off",
                    weight=w, source="registry")
    return _chk(cid, name, "warn", f"on (port {port})" + (", NLA required" if nla else ""),
                "Turn it off if you do not use it, and never forward its port to the internet", weight=w,
                source="registry")


def check_smb1(h: Host) -> dict:
    name, cid, w = "SMBv1", "smb1", 10
    svc = "SYSTEM\\CurrentControlSet\\Services\\"
    hint = "'Turn Windows features on or off' > untick SMB 1.0/CIFS File Sharing Support"
    server = _int(h.reg(HKLM, svc + "LanmanServer\\Parameters", "SMB1"))
    if server == 1:
        return _chk(cid, name, "fail", "the SMBv1 server is enabled (the protocol WannaCry used)", hint, weight=w,
                    source="registry")
    left = []
    if server is None and _int(h.reg(HKLM, svc + "srv", "Start")) not in (None, 4):
        left.append("server")   # driver installed and nothing says it is off
    if _int(h.reg(HKLM, svc + "mrxsmb10", "Start")) not in (None, 4):
        left.append("client")
    if left:
        return _chk(cid, name, "warn", f"the SMBv1 {' and '.join(left)} component is still installed", hint, weight=w,
                    source="registry")
    if not h.key_exists(HKLM, svc + "LanmanServer"):
        return _chk(cid, name, "unknown", "could not read the file-sharing service", weight=w)
    return _chk(cid, name, "pass", "off", weight=w, source="registry")


# ── 7. Listening ports ────────────────────────────────────────────────────

def check_listening(h: Host, firewall_closed: bool) -> dict:
    import ipaddress
    name, cid, w = "Listening Ports", "listening", 10
    exposed = {}
    for r in h.listeners():
        try:
            ip = ipaddress.ip_address(str(r["addr"]).split("%", 1)[0])
        except ValueError:
            continue
        if ip.is_loopback or ip.is_multicast:
            continue
        exposed.setdefault((r["proto"], r["port"]), r)
    tcp = [r for (p, _), r in sorted(exposed.items()) if p == "tcp"]
    items = [f"{r['proto']} {r['addr']}:{r['port']} {r['process'] or '?'} (pid {r['pid']})" for r in tcp]
    bad = [r for r in tcp if r["port"] in SUSPICIOUS_PORTS]
    if bad:
        return _chk(cid, name, "fail", "; ".join(f"port {r['port']} ({SUSPICIOUS_PORTS[r['port']]}): "
                                                 f"{r['process'] or '?'}" for r in bad),
                    "Find the program with `aegis network --listening` and stop it", items, w, "psutil")
    n = f"{len(tcp)} TCP port(s) reachable from the network"
    if tcp and not firewall_closed:
        return _chk(cid, name, "warn", n + ", with no firewall in front", "Turn the firewall on for every profile",
                    items, w, "psutil")
    return _chk(cid, name, "pass", n + (" only where the firewall has an allow rule" if tcp else ""), items=items,
                weight=w, source="psutil")


# ── 8. Secure Boot ────────────────────────────────────────────────────────

def check_secure_boot(h: Host) -> dict:
    name, cid, w = "Secure Boot", "secureboot", 5
    on = _int(h.reg(HKLM, "SYSTEM\\CurrentControlSet\\Control\\SecureBoot\\State", "UEFISecureBootEnabled"))
    hint = "Enable Secure Boot in the firmware setup (suspend BitLocker first)"
    if on is not None:
        return _chk(cid, name, "pass" if on else "warn", "on" if on else "off", "" if on else hint, weight=w,
                    source="registry")
    if _int(h.reg(HKLM, "SYSTEM\\CurrentControlSet\\Control", "PEFirmwareType")) == 1:
        return _chk(cid, name, "warn", "legacy BIOS boot, no Secure Boot", "Convert to UEFI (mbr2gpt), then enable it",
                    weight=w, source="registry")
    return _chk(cid, name, "unknown", "could not read the Secure Boot state", weight=w)


# ── 9. Startup items ──────────────────────────────────────────────────────

def check_startup(h: Host) -> dict:
    from . import windows_system
    items, missing = windows_system.startup_items(h)
    bad = [f"{x['id']}: {x['exec']}" for x in items if x["suspicious"] and x["enabled"]]
    note = f"; could not read: {', '.join(missing)}" if missing else ""
    if bad:
        return _chk("startup", "Startup Items", "warn", f"{len(bad)} suspicious item(s)" + note,
                    "Review them with `aegis startup --audit`", bad, 10, "registry")
    if missing:
        return _chk("startup", "Startup Items", "unknown", f"nothing suspicious in what was read{note}", weight=10)
    return _chk("startup", "Startup Items", "pass", f"{len(items)} item(s), none suspicious", weight=10,
                source="registry")


# ── The audit ─────────────────────────────────────────────────────────────

def _guarded(cid: str, name: str, weight: int, fn, *args) -> dict:
    """A check whose source refused to answer is unknown -- never a pass, never a crash."""
    try:
        return fn(*args)
    except Unreadable as e:
        return _chk(cid, name, "unknown", f"could not check: {e}"[:160], weight=weight)
    except Exception as e:
        return _chk(cid, name, "unknown", f"could not check: {type(e).__name__}", weight=weight)


def _query(h: Host, script: str, timeout: float) -> dict | None:
    try:
        r = h.ps(script, timeout)
    except Unreadable:
        return None
    return r if isinstance(r, dict) else None


def audit(h: Host | None = None, with_processes: bool = True) -> dict:
    """Run every check; returns the shape of linux_security.audit()."""
    h = h or Host()
    # The three PowerShell queries take seconds each and are independent.
    with ThreadPoolExecutor(max_workers=3, thread_name_prefix="aegis-win") as pool:
        center, volumes, wu = [f.result() for f in (pool.submit(_query, h, _CENTER_PS, 30),
                                                    pool.submit(_query, h, _BITLOCKER_PS, 30),
                                                    pool.submit(_query, h, _UPDATES_PS, 60))]
    fw = _guarded("firewall", "Firewall", 15, check_firewall, h, center)
    checks = [
        _guarded("defender", "Antivirus (real-time)", 20, check_defender, h, center),
        fw,
        _guarded("listening", "Listening Ports", 10, check_listening, h, fw["status"] == "pass"),
        _guarded("encryption", "Disk Encryption", 10, check_encryption, h, volumes),
        _guarded("uac", "User Account Control", 10, check_uac, h),
        _guarded("updates", "Windows Update", 15, check_updates, h, wu),
        _guarded("rdp", "Remote Desktop", 10, check_rdp, h),
        _guarded("smb1", "SMBv1", 10, check_smb1, h),
        _guarded("secureboot", "Secure Boot", 5, check_secure_boot, h),
        _guarded("startup", "Startup Items", 10, check_startup, h),
    ]
    if with_processes:
        from .linux_security import check_processes   # psutil-based, the same on every OS
        checks += check_processes()
    known = [c for c in checks if c["status"] != "unknown"]
    return {"platform": "Windows", "score": score(checks) if known else None,
            "coverage": f"{len(known)}/{len(checks)}", "root": h.admin, "checks": checks,
            "findings": [{"name": c["name"], "status": c["status"], "detail": c["detail"],
                          "fix_hint": c["fix_hint"], "items": c["items"]} for c in checks]}


# ── CLI ───────────────────────────────────────────────────────────────────

def run(json_out: bool = False, apply: bool = False, only: tuple[str, ...] = (), h: Host | None = None):
    result = audit(h, with_processes=not only or bool(set(only) & {"processes", "remote_tools"}))
    if only:
        result = dict(result, checks=[c for c in result["checks"] if c["id"] in only])
    if json_out:
        print(json.dumps(result, default=str))
        return result
    from rich.markup import escape
    from rich.table import Table
    from .utils import console
    s = result["score"]
    col = "dim" if s is None else "green" if s >= 80 else "yellow" if s >= 50 else "red"
    t = Table(title=f"Security Score: {'N/A' if s is None else s}/100  (checked {result['coverage']})",
              border_style=col)
    t.add_column("Check", style="cyan", width=24)
    t.add_column("Status", width=8)
    t.add_column("Details", overflow="fold")
    lab = {"pass": "[green]PASS[/]", "warn": "[yellow]WARN[/]", "fail": "[red]FAIL[/]", "unknown": "[dim]N/A[/]"}
    for c in sorted(result["checks"], key=lambda c: STATUS_ORDER.get(c["status"], 9)):
        t.add_row(c["name"], lab.get(c["status"], "?"), escape(c["detail"]))
    console.print(t)
    for c in result["checks"]:
        if c["items"] and (only or c["status"] in ("fail", "warn")):
            console.print(f"\n[bold]{c['name']}:[/]")
            for it in c["items"][:12]:
                console.print(f"  > {it}", markup=False)
    hints = [c for c in result["checks"] if c["status"] in ("fail", "warn") and c["fix_hint"]]
    if hints:
        console.print("\n[bold]Fixes:[/]")
        for i, c in enumerate(hints, 1):
            console.print(f"  {i}. {c['name']}: {c['fix_hint']}", markup=False)
    if any(c["status"] == "unknown" for c in result["checks"]):
        console.print("\n[dim]N/A = could not be read, and not counted in the score."
                      + ("" if result["root"] else " An administrator terminal may read more.") + "[/]")
    if apply:
        console.print("\n[yellow]--apply is Linux-only: on Windows aegis reports and never changes a setting.[/]")
    return result
