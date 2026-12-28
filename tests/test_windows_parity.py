"""Windows parity: security audit, startup / uninstall, health rows, cleaner
locations, and the Windows-only bugs of the shared engine.

Everything Windows is FAKED (a dict for the registry, canned JSON for
PowerShell), so the suite runs identically on macOS, Linux and Windows runners.
It proves the logic, not that a real Windows answers in these shapes.
"""
import io
import json
import ntpath
import os
import subprocess
import sys
import types
import xml.etree.ElementTree as ET

import pytest

from macmon_core import (
    app_webui, cleaner, config, duplicates, guard, health, platform_compat as pc, processes, sentinel, startup,
    uninstaller, utils, windows_security as ws, windows_system as wsys,
)

NOW = 1_800_000_000.0
LOCAL, ROAMING = "C:\\Users\\dev\\AppData\\Local", "C:\\Users\\dev\\AppData\\Roaming"
ENV = {"SystemDrive": "C:", "LOCALAPPDATA": LOCAL, "APPDATA": ROAMING, "ProgramData": "C:\\ProgramData",
       "ProgramFiles": "C:\\Program Files"}


class FakeRegistry:
    """{(hive, path): {name: value}}; a path in `denied` refuses to open."""

    def __init__(self, data=None, denied=()):
        self.data = {(h, p.lower()): dict(v) for (h, p), v in (data or {}).items()}
        self.denied = {p.lower() for p in denied}
        self.writes = []

    def _check(self, path):
        if "*" in self.denied or path.lower() in self.denied:
            raise ws.Unreadable(path)

    def values(self, hive, path):
        self._check(path)
        return self.data.get((hive, path.lower()))

    def subkeys(self, hive, path):
        self._check(path)
        pre = path.lower() + "\\"
        return [p[len(pre):] for h, p in self.data if h == hive and p.startswith(pre) and "\\" not in p[len(pre):]]

    def set_binary(self, hive, path, name, data):
        self.writes.append((hive, path, name, data))
        self.data.setdefault((hive, path.lower()), {})[name] = data


SYS = "SYSTEM\\CurrentControlSet\\"
UAC = "SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Policies\\System"
RUN = "Software\\Microsoft\\Windows\\CurrentVersion\\Run"
GOOD_REG = {
    **{("HKLM", ws._FW + p): {"EnableFirewall": 1} for p in ("DomainProfile", "StandardProfile", "PublicProfile")},
    ("HKLM", SYS + "Services\\MpsSvc"): {"Start": 2},
    ("HKLM", UAC): {"EnableLUA": 1, "ConsentPromptBehaviorAdmin": 5, "PromptOnSecureDesktop": 1},
    ("HKLM", SYS + "Control\\Terminal Server"): {"fDenyTSConnections": 1},
    ("HKLM", SYS + "Services\\LanmanServer"): {"Start": 2},
    ("HKLM", SYS + "Services\\LanmanServer\\Parameters"): {"SMB1": 0},
    ("HKLM", SYS + "Control\\SecureBoot\\State"): {"UEFISecureBootEnabled": 1},
}
GOOD_PS = {
    "SecurityCenter2": {"mp": {"RealTimeProtectionEnabled": True, "IsTamperProtected": True, "AntivirusSignatureAge": 0},
                        "av": [{"displayName": "Windows Defender", "productState": 397568}], "fw": []},
    "BitLockerProtection": {"C:": 1},
    "Microsoft.Update": {"installed": int(NOW - 3 * 86400), "pending": 0, "security": 0},
    "Get-ScheduledTask": [],
    "MSFT_PhysicalDisk": [{"name": "SSD", "health": 0}],
}


def make_host(reg=None, ps=None, denied=(), files=(), dirs=None, listeners=(), env=None, launch=None, base=True):
    data = dict(GOOD_REG) if base else {}
    data.update(reg or {})
    answers = dict(GOOD_PS)
    answers.update(ps or {})
    have = {f.lower() for f in files}

    def run_ps(script):
        for marker, ans in answers.items():
            if marker in script:
                if isinstance(ans, Exception):
                    raise ans
                return ans
        raise AssertionError("unexpected script: " + script[:80])

    def listdir(p):
        if p not in (dirs or {}):
            raise FileNotFoundError(p)
        return dirs[p]

    return ws.Host(registry=FakeRegistry(data, denied), ps=run_ps, listeners=lambda: list(listeners),
                   env=ENV if env is None else env, admin=False, exists=lambda p: p.lower() in have,
                   listdir=listdir, launch=launch, now=NOW)


def by_id(result):
    return {c["id"]: c for c in result["checks"]}


# ── the audit ────────────────────────────────────────────────────────────

def test_healthy_machine_scores_full():
    r = ws.audit(make_host(), with_processes=False)
    assert {c["id"]: c["status"] for c in r["checks"]} == {k: "pass" for k in (
        "defender", "firewall", "listening", "encryption", "uac", "updates", "rdp", "smb1", "secureboot", "startup")}
    assert r["score"] == 100 and r["coverage"] == "10/10"


def test_unreadable_machine_is_unknown_everywhere_and_never_a_pass():
    no = ws.Unreadable("denied")
    h = make_host(denied=["*"], ps={k: no for k in GOOD_PS})
    h._listeners = lambda: (_ for _ in ()).throw(ws.Unreadable("denied"))
    r = ws.audit(h, with_processes=False)
    assert {c["status"] for c in r["checks"]} == {"unknown"}
    assert r["coverage"] == "0/10" and r["score"] is None      # not a confident 100


def test_one_unreadable_check_costs_nothing_but_shows_in_the_coverage():
    r = ws.audit(make_host(denied=[UAC]), with_processes=False)
    assert by_id(r)["uac"]["status"] == "unknown" and r["score"] == 100 and r["coverage"] == "9/10"


def test_a_crashing_check_is_unknown_not_a_crash():
    h = make_host()
    h._listeners = lambda: 1 / 0
    c = by_id(ws.audit(h, with_processes=False))["listening"]
    assert c["status"] == "unknown" and "ZeroDivisionError" in c["detail"]


def test_real_host_off_windows_reads_nothing():
    if os.name == "nt":
        pytest.skip("has a registry")
    with pytest.raises(ws.Unreadable):
        ws.Registry().values("HKLM", "SOFTWARE")


# ── antivirus ────────────────────────────────────────────────────────────

OFF = {"RealTimeProtectionEnabled": False}


@pytest.mark.parametrize("center,status,word", [
    ({"mp": {"RealTimeProtectionEnabled": True, "AntivirusSignatureAge": 30}, "av": []}, "warn", "30 days"),
    ({"mp": OFF, "av": [{"displayName": "Other AV", "productState": 266240}]}, "pass", "Other AV"),
    ({"mp": OFF, "av": {"displayName": "Other AV", "productState": 262144}}, "fail", "OFF"),       # registered but off
    ({"mp": OFF, "av": [{"displayName": "Windows Defender", "productState": 397568}]}, "fail", "OFF"),
    ({"mp": OFF, "av": None}, "warn", "could not be listed"),                                       # Windows Server
    ({"mp": None, "av": None}, "unknown", "could not"),
    (None, "unknown", "could not"),
])
def test_defender(center, status, word):
    c = ws.check_defender(make_host(), center)
    assert c["status"] == status and word in c["detail"]


def test_defender_registry_proves_off_but_never_on():
    key = ("HKLM", ws._DEFENDER_POLICY)
    assert ws.check_defender(make_host({key: {"DisableAntiSpyware": 1}}), {"mp": None, "av": []})["status"] == "fail"
    assert ws.check_defender(make_host({key: {"DisableAntiSpyware": 0}}), {"mp": None, "av": []})["status"] == "unknown"


# ── firewall ─────────────────────────────────────────────────────────────

PUB = ("HKLM", ws._FW + "PublicProfile")


def test_firewall_off_policy_override_and_default_inbound():
    c = ws.check_firewall(make_host({PUB: {"EnableFirewall": 0}}), None)
    assert c["status"] == "fail" and "Public" in c["detail"]
    pol = {("HKLM", ws._FW_POLICY + "PublicProfile"): {"EnableFirewall": 1}}
    assert ws.check_firewall(make_host({PUB: {"EnableFirewall": 0}, **pol}), None)["status"] == "pass"
    c = ws.check_firewall(make_host({PUB: {"EnableFirewall": 1, "DefaultInboundAction": 0}}), None)
    assert c["status"] == "warn" and "Public" in c["detail"]


def test_firewall_missing_value_is_unknown_and_disabled_service_fails():
    assert ws.check_firewall(make_host({PUB: {}}), None)["status"] == "unknown"
    h = make_host({("HKLM", SYS + "Services\\MpsSvc"): {"Start": 4}})
    assert ws.check_firewall(h, None)["status"] == "fail"
    assert ws.check_firewall(h, {"fw": [{"displayName": "Suite FW", "productState": 266240}]})["status"] == "pass"


# ── encryption, UAC, RDP, SMBv1, Secure Boot ─────────────────────────────

@pytest.mark.parametrize("vols,status", [
    ({"C:": 1}, "pass"), ({"C:": 2}, "warn"), ({"C:": 5}, "warn"), ({"C:": 8}, "warn"),
    ({"C:": 1, "D:": 2}, "warn"), ({"C:": 1, "D:": None}, "pass"),
    ({"C:": None}, "unknown"), ({"C:": 0}, "unknown"), ({"D:": 1}, "unknown"), (None, "unknown"),
])
def test_encryption(vols, status):
    assert ws.check_encryption(make_host(), vols)["status"] == status


@pytest.mark.parametrize("vals,status", [
    ({"EnableLUA": 0}, "fail"), ({"EnableLUA": 1, "ConsentPromptBehaviorAdmin": 0}, "fail"),
    ({"EnableLUA": 1, "PromptOnSecureDesktop": 0}, "warn"), ({"EnableLUA": 1}, "pass"), ({}, "unknown"),
])
def test_uac(vals, status):
    assert ws.check_uac(make_host({("HKLM", UAC): vals}))["status"] == status


def test_rdp():
    ts = SYS + "Control\\Terminal Server"
    on = {("HKLM", ts): {"fDenyTSConnections": 0}}
    tcp = ("HKLM", ts + "\\WinStations\\RDP-Tcp")
    c = ws.check_rdp(make_host({**on, tcp: {"UserAuthentication": 1, "PortNumber": 3390}}))
    assert c["status"] == "warn" and "3390" in c["detail"]
    assert ws.check_rdp(make_host({**on, tcp: {"UserAuthentication": 0}}))["status"] == "fail"
    assert ws.check_rdp(make_host({("HKLM", ts): {}}))["status"] == "unknown"


def test_smb1():
    par, srv, cli = (("HKLM", SYS + "Services\\" + x) for x in ("LanmanServer\\Parameters", "srv", "mrxsmb10"))
    assert ws.check_smb1(make_host({par: {"SMB1": 1}}))["status"] == "fail"
    assert ws.check_smb1(make_host({par: {}}))["status"] == "pass"                    # component not installed
    assert "server" in ws.check_smb1(make_host({par: {}, srv: {"Start": 3}}))["detail"]
    assert ws.check_smb1(make_host({cli: {"Start": 2}}))["status"] == "warn"
    assert ws.check_smb1(make_host({cli: {"Start": 4}}))["status"] == "pass"
    assert ws.check_smb1(make_host(base=False))["status"] == "unknown"


def test_secure_boot():
    st = ("HKLM", SYS + "Control\\SecureBoot\\State")
    assert ws.check_secure_boot(make_host({st: {"UEFISecureBootEnabled": 0}}))["status"] == "warn"
    assert ws.check_secure_boot(make_host(base=False))["status"] == "unknown"
    bios = {("HKLM", SYS + "Control"): {"PEFirmwareType": 1}}
    assert "BIOS" in ws.check_secure_boot(make_host(bios, base=False))["detail"]


# ── updates ──────────────────────────────────────────────────────────────

WU_OK = GOOD_PS["Microsoft.Update"]


def test_updates():
    off = {("HKLM", "SOFTWARE\\Policies\\Microsoft\\Windows\\WindowsUpdate\\AU"): {"NoAutoUpdate": 1}}
    reboot = {("HKLM", ws._CBS + "\\RebootPending"): {}}
    paused = {("HKLM", "SOFTWARE\\Microsoft\\WindowsUpdate\\UX\\Settings"):
              {"PauseUpdatesExpiryTime": "2099-01-01T00:00:00Z"}}
    assert ws.check_updates(make_host(), WU_OK)["status"] == "pass"
    assert ws.check_updates(make_host(off), WU_OK)["status"] == "warn"
    assert ws.check_updates(make_host(off), dict(WU_OK, security=2, pending=2))["status"] == "fail"
    assert ws.check_updates(make_host(), dict(WU_OK, security=2, pending=2))["status"] == "warn"
    assert ws.check_updates(make_host(), dict(WU_OK, pending=3))["status"] == "pass"          # drivers, not security
    assert "restart" in ws.check_updates(make_host(reboot), WU_OK)["detail"]
    assert "2099" in ws.check_updates(make_host(paused), WU_OK)["detail"]
    assert ws.check_updates(make_host(), dict(WU_OK, installed=int(NOW - 90 * 86400)))["status"] == "warn"


def test_updates_not_answered_is_unknown_and_never_installed_is_not_a_date():
    assert ws.check_updates(make_host(), None)["status"] == "unknown"
    c = ws.check_updates(make_host(), dict(WU_OK, installed=-2209161600))
    assert "ago" not in c["detail"] and c["status"] == "pass"


# ── listening ports ──────────────────────────────────────────────────────

def L(port, addr="0.0.0.0", proto="tcp", process="svc.exe"):
    return {"proto": proto, "addr": addr, "port": port, "pid": 9, "process": process}


def test_listening():
    rows = [L(445), L(445, "::"), L(8080, "127.0.0.1"), L(9000, "::1"), L(5353, "224.0.0.251", "udp"),
            L(139, "fe80::1%7")]
    c = ws.check_listening(make_host(listeners=rows), True)
    assert c["status"] == "pass" and c["detail"].startswith("2 TCP")       # 445 once, 139; loopback is not exposure
    assert ws.check_listening(make_host(listeners=rows), False)["status"] == "warn"
    assert ws.check_listening(make_host(listeners=[L(4444, process="nc.exe")]), True)["status"] == "fail"


# ── PowerShell transport ─────────────────────────────────────────────────

def _real_ps(monkeypatch, result):
    seen = {}

    def run(argv, **kw):
        seen.update(argv=argv, kw=kw)
        if isinstance(result, Exception):
            raise result
        return types.SimpleNamespace(returncode=result[0], stdout=result[1], stderr=b"")
    monkeypatch.setattr(ws.subprocess, "run", run)
    return ws.Host(registry=FakeRegistry()), seen


def test_ps_parses_json_and_is_bounded(monkeypatch):
    h, seen = _real_ps(monkeypatch, (0, b"\xef\xbb\xbf{\"a\": 1}\r\n"))
    assert h.ps("x", 7) == {"a": 1}
    assert seen["kw"]["timeout"] == 7 and seen["kw"]["stdin"] == subprocess.DEVNULL
    assert seen["argv"][0].endswith("\\System32\\WindowsPowerShell\\v1.0\\powershell.exe")   # never from the cwd


@pytest.mark.parametrize("result", [(1, b""), (0, b"not json"), subprocess.TimeoutExpired("p", 1), FileNotFoundError()])
def test_ps_failure_is_unreadable(monkeypatch, result):
    h, _ = _real_ps(monkeypatch, result)
    with pytest.raises(ws.Unreadable):
        h.ps("x")


def test_scripts_hold_no_double_quote():
    # they travel as one -Command argument; a double quote would need escaping
    for s in (ws._CENTER_PS, ws._BITLOCKER_PS, ws._UPDATES_PS, wsys._TASKS_PS, wsys._DISKS_PS):
        assert '"' not in s and s.count("{") == s.count("}") and s.count("(") == s.count(")")


def test_security_json_output(capsys):
    ws.run(json_out=True, only=("firewall", "uac"), h=make_host())
    d = json.loads(capsys.readouterr().out)
    assert [c["id"] for c in d["checks"]] == ["firewall", "uac"] and d["platform"] == "Windows"


# ── startup ──────────────────────────────────────────────────────────────

APPROVED = wsys._APPROVED
STARTUP = ntpath.join(ROAMING, "Microsoft\\Windows\\Start Menu\\Programs\\Startup")


def startup_host(**kw):
    reg = {
        ("HKCU", RUN): {"Chat": '"C:\\Program Files\\Chat\\chat.exe" --hidden', "Gone": "C:\\Old App\\old.exe /s",
                        "Evil": "powershell.exe -w hidden -enc SQBFAFgA", "Bare": "SomeTray.exe"},
        ("HKLM", RUN): {"Audio": "%ProgramFiles%\\Audio Suite\\tray.exe -x"},
        ("HKCU", APPROVED + "\\Run"): {"Chat": b"\x03" + b"\0" * 11},
        ("HKLM", APPROVED + "\\Run"): {"Audio": b"\x02" + b"\0" * 11},
    }
    tasks = {"name": "Updater", "path": "\\Vendor\\", "state": 1, "exec": "C:\\V\\up.exe /q"}   # one = not a list
    kw.setdefault("ps", {"Get-ScheduledTask": tasks})
    return make_host(reg, files=["C:\\Program Files\\Chat\\chat.exe", "C:\\Program Files\\Audio Suite\\tray.exe",
                                 "C:\\V\\up.exe", STARTUP + "\\Notes.lnk"],
                     dirs={STARTUP: ["Notes.lnk", "desktop.ini"]}, **kw)


def test_startup_items():
    items, missing = wsys.startup_items(startup_host())
    it = {x["id"]: x for x in items}
    assert missing == [] and set(it) == {"Chat", "Gone", "Evil", "Bare", "Audio", "Notes.lnk", "Updater"}
    assert not it["Chat"]["enabled"] and it["Audio"]["enabled"] and not it["Updater"]["enabled"]
    assert [k for k, x in it.items() if x["broken"]] == ["Gone"]              # a bare name proves nothing
    assert [k for k, x in it.items() if x["suspicious"]] == ["Evil"]
    assert it["Updater"]["path"] == "\\Vendor\\Updater"


def test_startup_disable_is_task_managers_flag_and_reverses():
    h = startup_host()

    def get(name):
        return next(x for x in wsys.startup_items(h)[0] if x["id"] == name)
    assert wsys.disable_item(get("Gone"), h).startswith("disabled")
    hive, path, name, data = h.registry.writes[0]
    assert (hive, path, name) == ("HKCU", APPROVED + "\\Run", "Gone") and len(data) == 12 and data[0] == 3
    assert not get("Gone")["enabled"]
    wsys.enable_item(get("Gone"), h)
    assert get("Gone")["enabled"]
    assert ("HKCU", RUN) == (h.registry.writes[0][0], RUN) and "Gone" in h.registry.data[("HKCU", RUN.lower())]


def test_startup_never_changes_machine_items_or_tasks():
    h = startup_host()
    for name in ("Audio", "Updater"):
        x = next(i for i in wsys.startup_items(h)[0] if i["id"] == name)
        assert "yourself" in wsys.disable_item(x, h) or "Task Manager" in wsys.disable_item(x, h)
    assert h.registry.writes == []


def test_startup_says_what_it_could_not_read():
    h = startup_host(ps={"Get-ScheduledTask": ws.Unreadable("timeout")})
    assert wsys.startup_items(h)[1] == ["scheduled tasks"]
    assert ws.check_startup(h)["status"] == "warn"            # Evil was still found
    h2 = make_host(ps={"Get-ScheduledTask": ws.Unreadable("timeout")})
    assert ws.check_startup(h2)["status"] == "unknown"


@pytest.mark.parametrize("cmd,exe,args", [
    ('"C:\\A B\\x.exe" /u', "C:\\A B\\x.exe", "/u"),
    ("C:\\Program Files\\Real App\\u.exe /S /D=1", "C:\\Program Files\\Real App\\u.exe", "/S /D=1"),   # on disk
    ("C:\\Not There\\u.exe /S", "C:\\Not There\\u.exe", "/S"),
    ("tool -x", "tool", "-x"), ("", "", ""),
])
def test_split_command(cmd, exe, args):
    h = make_host(files=["C:\\Program Files\\Real App\\u.exe"])
    assert wsys.split_command(h, cmd) == (exe, args)


# ── uninstall ────────────────────────────────────────────────────────────

UN = wsys._CV + "\\Uninstall\\"
GUID = "{12345678-1234-1234-1234-123456789ABC}"


def apps_host(**kw):
    reg = {
        ("HKLM", UN + "Editor_is1"): {"DisplayName": "Editor", "DisplayVersion": "2", "EstimatedSize": 1024,
                                      "UninstallString": '"C:\\Program Files\\Editor\\unins000.exe"'},
        ("HKLM", UN + GUID): {"DisplayName": "Office Pack", "WindowsInstaller": 1,
                              "UninstallString": "MsiExec.exe /I" + GUID},
        ("HKLM", UN + "comp"): {"DisplayName": "Hidden part", "SystemComponent": 1},
        ("HKLM", UN + "KB1"): {"DisplayName": "Update for Editor", "ParentKeyName": "Editor_is1"},
        ("HKLM", UN + "blank"): {},
        ("HKCU", UN + "share"): {"DisplayName": "Share Tool", "UninstallString": "\\\\srv\\x\\un.exe"},
        ("HKCU", UN + "sh"): {"DisplayName": "Shelly", "UninstallString": "cmd.exe /c del C:\\x"},
    }
    return make_host(reg, files=["C:\\Program Files\\Editor\\unins000.exe", LOCAL + "\\Editor"], **kw)


def test_installed_apps_hides_components_and_updates():
    apps, missing = wsys.installed_apps(apps_host())
    assert missing == [] and [a["name"] for a in apps] == ["Editor", "Office Pack", "Share Tool", "Shelly"]
    assert apps[0]["size"] == 1024 * 1024


def test_uninstall_command_only_local_programs_or_msiexec():
    h = apps_host()
    a = {x["name"]: x for x in wsys.installed_apps(h)[0]}
    assert wsys.uninstall_command(a["Editor"], h) == ("C:\\Program Files\\Editor\\unins000.exe", "")
    exe, args = wsys.uninstall_command(a["Office Pack"], h)
    assert exe.endswith("\\System32\\msiexec.exe") and args.lower() == "/x " + GUID.lower()        # /x, not the /I of the registry
    assert wsys.uninstall_command(a["Share Tool"], h) is None and wsys.uninstall_command(a["Shelly"], h) is None


def test_uninstaller_starts_only_after_a_yes(monkeypatch):
    started, asked = [], []
    h = apps_host(launch=lambda exe, args: started.append(exe))
    monkeypatch.setattr(utils, "confirm_action", lambda msg, **kw: (asked.append(kw), False)[1])
    monkeypatch.setattr(utils, "log_action", lambda *a: None)
    wsys.run_uninstaller("editor", scan_only=True, h=h)
    assert asked == [] and started == []
    wsys.run_uninstaller("editor", h=h)
    assert asked == [{}] and started == []                    # no force_yes ever reaches the prompt
    monkeypatch.setattr(utils, "confirm_action", lambda msg, **kw: True)
    wsys.run_uninstaller("editor", h=h)
    assert started == ["C:\\Program Files\\Editor\\unins000.exe"]


def test_leftovers_never_escape_the_data_folders():
    h = apps_host()
    assert wsys.leftovers({"name": "Editor"}, h) == [LOCAL + "\\Editor"]
    for bad in ("..", "a\\b", "C:", ". "):
        assert wsys.leftovers({"name": bad}, h) == []


# ── health ───────────────────────────────────────────────────────────────

def test_health_rows():
    vols = [("C:\\", 100 << 30, 1 << 30), ("D:\\", 1000 << 30, 5 << 30)]
    h = make_host({("HKLM", ws._WU + "\\RebootRequired"): {}},
                  ps={"MSFT_PhysicalDisk": {"name": "Old HDD", "health": 2}})
    rows = {r["name"]: r for r in wsys.health_checks(h, vols)}
    assert rows["Pending Restart"]["status"] == "warn" and rows["Drive Health"]["status"] == "fail"
    assert rows["Disk Free D:\\"]["status"] == "fail" and "Disk Free C:\\" not in rows


def test_health_unknown_rows_are_not_scored():
    no = ws.Unreadable("x")
    rows = wsys.health_checks(make_host(denied=["*"], ps={"MSFT_PhysicalDisk": no, "Get-ScheduledTask": no}), [])
    assert {r["status"] for r in rows} == {"unknown"}
    assert health._calculate_score(rows + [{"status": "pass"}]) == 100


# ── cleaner locations ────────────────────────────────────────────────────

CH, FX = LOCAL + "\\Google\\Chrome\\User Data", LOCAL + "\\Mozilla\\Firefox\\Profiles"


def test_browser_caches_are_exact_folders_only():
    files = [CH + "\\Default\\Cache", CH + "\\Profile 2\\Code Cache", CH + "\\Default\\Network", CH + "\\ShaderCache",
             CH + "\\Default\\Login Data", CH + "\\Backup\\Cache", FX + "\\ab.default\\cache2"]
    h = make_host(files=files, dirs={CH: ["Default", "Profile 2", "Backup", "Local State"], FX: ["ab.default"]})
    got = wsys.browser_cache_dirs(h)
    assert sorted(p for _, p in got) == sorted([files[0], files[1], files[3], files[6]])
    assert not any(w in p for _, p in got for w in ("Network", "Login", "Cookies", "Storage", "Roaming"))
    assert {b for b, _ in wsys.browser_cache_dirs(h, ["firefox"])} == {"firefox"}


def test_no_localappdata_means_no_locations():
    h = make_host(env={})
    assert wsys.crash_dirs(h) == [] and wsys.browser_cache_dirs(h) == []


def test_running_browser_is_skipped_and_cookies_refused(monkeypatch, tmp_path, capsys):
    for b in ("chrome", "firefox"):
        (tmp_path / b).mkdir()
        (tmp_path / b / "f").write_bytes(b"x" * 10)
    monkeypatch.setattr(cleaner, "IS_WINDOWS", True)
    monkeypatch.setattr(wsys, "browser_cache_dirs", lambda h=None, names=None: [
        (b, str(tmp_path / b)) for b in ("chrome", "firefox")])
    monkeypatch.setattr(cleaner.psutil, "process_iter",
                        lambda attrs: [types.SimpleNamespace(info={"name": "Chrome.exe"})])
    assert [r["name"] for r in cleaner._scan_all_browsers()] == ["Firefox Cache"]
    assert cleaner._running_browsers({"chrome", "chromium", "edge"}) == {"chrome", "chromium"}   # one exe name
    monkeypatch.setattr(cleaner, "_execute_clean", lambda *a: pytest.fail("cookies must be refused"))
    cleaner._clean_browsers(all_browsers=True, cookies=True, force_yes=True)


@pytest.mark.skipif(sys.platform == "darwin", reason="macOS moves the creation date back with the mtime")
def test_fresh_files_with_an_old_mtime_are_not_old_on_windows(monkeypatch, tmp_path):
    f = tmp_path / "setup.dat"
    f.write_text("x")
    os.utime(f, (1, 1))                                       # an archive's own date
    monkeypatch.setattr(cleaner, "IS_WINDOWS", True)
    assert cleaner._scan_old_files(tmp_path, f.stat().st_ctime - 10)[1] == 0
    assert cleaner._scan_old_files(tmp_path, f.stat().st_ctime + 10)[1] == 1
    (tmp_path / "_MEI123").mkdir()
    (tmp_path / "_MEI123" / "lib.dll").write_text("x")
    assert cleaner._scan_old_files(tmp_path, f.stat().st_ctime + 10)[1] == 1


def test_walkers_do_not_enter_junctions(monkeypatch, tmp_path):
    (tmp_path / "t" / "link").mkdir(parents=True)
    (tmp_path / "t" / "link" / "precious.txt").write_text("x" * 50)
    monkeypatch.setattr(pc, "IS_WINDOWS", True)
    real = os.lstat

    def lstat(p, *a, **k):
        if os.path.basename(str(p)) == "link":
            return types.SimpleNamespace(st_reparse_tag=pc._REPARSE_JUNCTION)
        return real(p, *a, **k)
    monkeypatch.setattr(pc, "os", types.SimpleNamespace(path=os.path, lstat=lstat))
    assert list(cleaner._regular_files(tmp_path / "t")) == []
    assert utils.dir_size(tmp_path / "t") == 0
    assert list(duplicates._walk_files(tmp_path / "t")) == []


# ── Trash-first on Windows ───────────────────────────────────────────────

def test_trash_refusal(monkeypatch):
    assert pc.trash_refusal("/x") is None or pc.IS_WINDOWS
    monkeypatch.setattr(pc, "IS_WINDOWS", True)
    monkeypatch.setattr(pc.os.path, "abspath", lambda p: p)
    kinds = {"C:\\": 3, "E:\\": 2, "Z:\\": 4}
    assert pc.trash_refusal("C:\\a", kinds.get) is None and pc.trash_refusal("\\\\?\\C:\\a", kinds.get) is None
    for p in ("E:\\a", "Z:\\a", "\\\\nas\\share\\a"):
        assert pc.trash_refusal(p, kinds.get)


@pytest.mark.parametrize("mod", [cleaner, duplicates])
def test_no_recycle_bin_means_skipped_not_deleted(mod, monkeypatch, tmp_path):
    f = tmp_path / "a"
    f.write_text("x")
    monkeypatch.setattr(mod, "trash_refusal", lambda p: "network path")
    monkeypatch.setattr(mod, "send2trash", lambda p: pytest.fail("would delete for good"))
    assert mod._trash_or_rm(f) is False and f.exists()


def test_cloud_placeholder():
    assert pc.is_cloud_placeholder(types.SimpleNamespace(st_file_attributes=0x400020))
    assert not pc.is_cloud_placeholder(types.SimpleNamespace(st_file_attributes=0x20))
    assert not pc.is_cloud_placeholder(types.SimpleNamespace())


# ── processes ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("name", ["csrss.exe", "Winlogon.exe", "lsass.exe", "svchost.exe", "explorer.exe", "Registry"])
def test_windows_critical_processes_are_protected(name, monkeypatch):
    monkeypatch.setattr(processes, "IS_WINDOWS", True)
    assert processes._is_protected_target(999_999, name)
    assert processes._is_protected_target(4, "whatever")
    monkeypatch.setattr(processes, "IS_WINDOWS", False)
    assert not processes._is_protected_target(999_999, name)   # "registry" is an ordinary name elsewhere


def test_the_shell_behind_the_launcher_is_protected(monkeypatch):
    monkeypatch.setattr(processes, "IS_WINDOWS", True)
    monkeypatch.setattr(processes, "_ancestor_pids", lambda: frozenset({777_777}))
    assert processes._is_protected_target(777_777, "pwsh.exe") and not processes._is_protected_target(777_778, "pwsh.exe")


@pytest.mark.parametrize("nice,cls", [(-20, 0x80), (-5, 0x8000), (0, 0x20), (10, 0x4000), (19, 0x40)])
def test_nice_maps_to_priority_classes(nice, cls, monkeypatch):
    monkeypatch.setattr(processes, "IS_WINDOWS", True)
    assert processes._nice_value(nice) == cls
    monkeypatch.setattr(processes, "IS_WINDOWS", False)
    assert processes._nice_value(nice) == nice


def test_exe_suffix_does_not_hide_the_category():
    assert utils.categorize_process("Code.exe") == "ide" and utils.categorize_process("node.exe") == "node"
    assert utils.categorize_process("svchost.exe") == "other"


def test_idle_process_is_not_a_runaway():
    idle = {"pid": 0, "name": "System Idle Process", "cpu": 780.0, "rss": 0}
    assert sentinel._top_proc([idle, {"pid": 9, "name": "a.exe", "cpu": 4.0, "rss": 0}])[0] == "a.exe"


def test_unreadable_port_holder_is_not_dead(monkeypatch):
    conn = types.SimpleNamespace(laddr=types.SimpleNamespace(port=8080), pid=9)
    monkeypatch.setattr(processes.psutil, "net_connections", lambda kind: [conn])

    def process(exc):
        def make(pid):
            raise exc(pid)
        return make
    monkeypatch.setattr(processes.psutil, "Process", process(processes.psutil.AccessDenied))
    assert processes._find_dead_port_holders([8080]) == []
    monkeypatch.setattr(processes.psutil, "Process", process(processes.psutil.NoSuchProcess))
    assert processes._find_dead_port_holders([8080]) == []   # gone: nothing left to kill, the PID may be reused


def test_guard_pauses_without_posix_signals(monkeypatch):
    import psutil
    calls = []
    monkeypatch.setattr(guard, "signal", types.SimpleNamespace(SIGTERM=15))
    monkeypatch.setattr(psutil, "Process", lambda pid: types.SimpleNamespace(
        suspend=lambda: calls.append(("suspend", pid)), resume=lambda: calls.append(("resume", pid))))
    guard.Signaller().suspend(5)
    guard.Signaller().resume(5)
    assert calls == [("suspend", 5), ("resume", 5)]


# ── sentinel: scheduler, state file, config, ping ────────────────────────

NS = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}


def test_task_xml_runs_on_battery_every_minute():
    cmd = ["C:\\Dev & Co\\pythonw.exe", "C:\\Dev & Co\\macmon.py", "sentinel", "--sample"]
    root = ET.fromstring(sentinel._task_xml(cmd, "PC\\dev").split("?>", 1)[1])

    def text(path):
        return root.find(path, NS).text
    assert text(".//t:Interval") == "PT1M" and text(".//t:UserId") == "PC\\dev"
    assert text(".//t:DisallowStartIfOnBatteries") == "false" and text(".//t:StopIfGoingOnBatteries") == "false"
    assert text(".//t:Command") == cmd[0]
    assert text(".//t:Arguments") == '"C:\\Dev & Co\\macmon.py" sentinel --sample'


def test_schtasks_falls_back_when_the_xml_is_refused(monkeypatch, tmp_path):
    monkeypatch.setattr(sentinel, "MACMON_DIR", tmp_path)
    calls = []

    def run(argv, **kw):
        calls.append(argv)
        return types.SimpleNamespace(returncode=1 if "/xml" in argv else 0, stderr="no", stdout="")
    monkeypatch.setattr(sentinel, "_run", run)
    assert sentinel._schtasks_install(["py w.exe", "sentinel"]) == (True, "")
    assert calls[1][calls[1].index("/tr") + 1] == '"py w.exe" sentinel' and list(tmp_path.iterdir()) == []


def test_pip_launcher_is_replaced_by_the_windowless_interpreter(tmp_path):
    exe = tmp_path / "aegis.exe"
    assert sentinel._prefer_pythonw([str(exe), "sentinel"]) == [str(exe), "sentinel"]
    (tmp_path / "pythonw.exe").write_text("")
    assert sentinel._prefer_pythonw([str(exe), "sentinel"]) == [str(tmp_path / "pythonw.exe"), "-m", "macmon", "sentinel"]


@pytest.mark.parametrize("line,ms", [
    ("Reply from 1.1.1.1: bytes=32 time=12ms TTL=55", 12.0), ("Reply from 1.1.1.1: bytes=32 time<1ms TTL=55", 1.0),
    ("Antwort von 1.1.1.1: Bytes=32 Zeit=9ms TTL=55", 9.0),
    ("R\ufffdponse de 1.1.1.1 : octets=32 temps=14 ms TTL=55", 14.0),
    ("\ufffd\ufffd=32 \ufffd\ufffd=7\ufffd\ufffd TTL=55", 7.0), ("Request timed out.", None),
])
def test_ping_is_read_in_any_language(line, ms, monkeypatch):
    monkeypatch.setattr(sentinel, "IS_WINDOWS", True)
    monkeypatch.setattr(sentinel, "_run", lambda *a, **k: types.SimpleNamespace(stdout=line))
    assert sentinel._ping_rtt() == ms


def test_conf_saved_by_notepad_is_read(monkeypatch, tmp_path):
    conf = tmp_path / "sentinel.conf"
    conf.write_text('{"ram_pct": 77}', encoding="utf-8-sig")
    monkeypatch.setattr(sentinel, "CONF", conf)
    assert sentinel._conf()["ram_pct"] == 77
    sentinel._write_conf({"ai_fleet": 3})
    assert json.loads(conf.read_text()) == {"ram_pct": 77, "ai_fleet": 3}      # the BOM no longer wipes the rest


def test_state_lock_uses_msvcrt_without_fcntl(monkeypatch, tmp_path):
    held, log = [True, False], []

    def locking(fd, mode, n):
        log.append((mode, n))
        if mode == 2 and held.pop(0):
            raise PermissionError(13, "locked")
    monkeypatch.setitem(sys.modules, "fcntl", None)            # import fcntl -> ImportError
    monkeypatch.setitem(sys.modules, "msvcrt", types.SimpleNamespace(LK_NBLCK=2, LK_UNLCK=0, locking=locking))
    monkeypatch.setattr(sentinel, "ASTATE", tmp_path / "sentinel.state")
    with sentinel._astate_lock(timeout=2):
        assert log == [(2, 1), (2, 1)]
    assert log[-1] == (0, 1)


def test_replace_retries_while_a_reader_holds_the_file(monkeypatch):
    fails = [1, 1]

    def replace(a, b):
        if fails:
            fails.pop()
            raise PermissionError(13, "in use")
    monkeypatch.setattr(sentinel, "IS_WINDOWS", True)
    monkeypatch.setattr(sentinel, "os", types.SimpleNamespace(replace=replace))
    monkeypatch.setattr(sentinel.time, "sleep", lambda s: None)
    sentinel._replace("a", "b")
    assert fails == []


# ── platform layer ───────────────────────────────────────────────────────

def test_system_drive_not_current_drive(monkeypatch):
    monkeypatch.setattr(pc, "IS_WINDOWS", True)
    monkeypatch.setattr(pc, "IS_MAC", False)
    monkeypatch.setenv("SystemDrive", "D:")
    assert pc.root_disk_path() == "D:\\"


def test_notification_text_never_enters_the_script(monkeypatch):
    seen = {}
    for k, v in (("IS_MAC", False), ("IS_LINUX", False), ("IS_WINDOWS", True)):
        monkeypatch.setattr(pc, k, v)
    from macmon_core import notices
    real = notices.show
    monkeypatch.setattr(notices, "show", lambda n: real(n, "windows", run=lambda argv, **kw: seen.update(argv=argv, env=kw["env"])))
    evil = "x\u2019); Start-Process calc; (\u2019.exe is at 99% CPU"      # U+2019 closes a PowerShell literal
    pc.notify("AegisForge", evil)
    assert not any("calc" in a for a in seen["argv"]) and "calc" in seen["env"]["AEGIS_B"]


def test_undecodable_tool_output_does_not_raise():
    out, _, rc = utils.run_cmd([sys.executable, "-c", "import sys; sys.stdout.buffer.write(b'f\\x81\\xffr')"])
    assert rc == 0 and out.startswith("f") and out.endswith("r")


def test_redirected_output_does_not_raise(monkeypatch):
    raw = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr(utils, "os", types.SimpleNamespace(name="nt"))
    monkeypatch.setattr(utils, "sys", types.SimpleNamespace(stdout=raw, stderr=None))   # pythonw has no stderr
    utils._tolerant_stdio()
    raw.write("\u2588 ok")


def test_config_edit_on_windows(monkeypatch, tmp_path):
    calls = []
    cfg = tmp_path / "config.toml"
    cfg.write_text("")
    monkeypatch.setattr(config, "CONFIG_PATH", cfg)
    monkeypatch.setattr(pc, "IS_WINDOWS", True)
    monkeypatch.setattr(config.subprocess, "run", lambda argv: calls.append(argv))
    monkeypatch.delenv("EDITOR", raising=False)
    config.edit_config()
    monkeypatch.setenv("EDITOR", '"C:\\Program Files\\Ed\\ed.exe" --wait')
    config.edit_config()
    assert calls == [["notepad", str(cfg)], ["C:\\Program Files\\Ed\\ed.exe", "--wait", str(cfg)]]


# ── wiring ───────────────────────────────────────────────────────────────

def test_commands_and_app_reach_the_windows_modules(monkeypatch):
    seen = []
    monkeypatch.setattr(pc, "IS_LINUX", False)
    monkeypatch.setattr(pc, "IS_WINDOWS", True)
    monkeypatch.setattr(wsys, "run_startup", lambda **kw: seen.append("startup"))
    monkeypatch.setattr(wsys, "run_uninstaller", lambda **kw: seen.append("uninstall"))
    monkeypatch.setattr(ws, "run", lambda **kw: seen.append(kw["only"]))
    startup.run_startup(list_items=True)
    uninstaller.run_uninstaller(list_apps=True)
    from macmon_core import security
    security.run_security(scan=True)
    security.run_security(firewall=True)
    security.run_security(block_ip="192.0.2.1")                # macOS-only: a message, no scan
    assert seen == ["startup", "uninstall", (), ("firewall",)]
    monkeypatch.setattr(ws, "audit", lambda: {"score": 90, "findings": [], "coverage": "9/10"})
    d = app_webui.security_dict()
    assert d["score"] == 90 and d["coverage"] == "9/10"


def test_run_renders(capsys):
    ws.run(h=make_host({("HKLM", UAC): {"EnableLUA": 0}}, denied=[ws._FW + "PublicProfile"]), only=("uac", "firewall"),
           apply=True)
    wsys.run_startup(h=startup_host())
    wsys.run_startup(audit=True, h=startup_host())
    wsys.run_uninstaller(list_apps=True, h=apps_host())
