"""Phone settings over adb: read, propose, apply, verify, put back.

Same method as a careful technician: a plan of small steps. Each step says what the
setting is now, what it should be, why, and whether this tool can change it. Nothing is
written unless asked. A write is always re-read: a phone that says "ok" and keeps its old
value is reported as refused, never as done. Every original value is saved first, so
``--undo`` puts the phone back exactly as it was.

The list of settings is data (``phone_settings.json``), shared with the Android app.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Callable, Dict, List, Optional

from macmon_core.utils import MACMON_DIR

CATALOG = Path(__file__).with_name("phone_settings.json")
APP_ID = "co.soclose.aegisforge"
_SERIAL = re.compile(r"^[A-Za-z0-9._:\-]{1,128}$")
_VALUE = re.compile(r"^[A-Za-z0-9._\-]{1,64}$")

# states of one step
OK, FIX, CHOICE, MANUAL, UNREAD = "ok", "fix", "choice", "manual", "unread"

Shell = Callable[[str], str]


class PhoneError(RuntimeError):
    """adb is missing, the phone is not reachable or not authorised."""


def catalog() -> List[dict]:
    return json.loads(CATALOG.read_text(encoding="utf-8"))["items"]


# -- adb ---------------------------------------------------------------------

def adb_path() -> Optional[str]:
    found = shutil.which("adb")
    if found:
        return found
    exe = "adb.exe" if os.name == "nt" else "adb"
    roots = [os.environ.get("ANDROID_HOME"), os.environ.get("ANDROID_SDK_ROOT"),
             Path.home() / "Library/Android/sdk", Path.home() / "Android/Sdk"]
    if os.environ.get("LOCALAPPDATA"):
        roots.append(Path(os.environ["LOCALAPPDATA"]) / "Android/Sdk")
    for root in roots:
        if root and (Path(root) / "platform-tools" / exe).is_file():
            return str(Path(root) / "platform-tools" / exe)
    return None


def _adb(args: List[str], timeout: float = 20) -> str:
    exe = adb_path()
    if not exe:
        raise PhoneError("adb is not installed (Android platform-tools)")
    try:
        r = subprocess.run([exe, *args], capture_output=True, text=True, stdin=subprocess.DEVNULL,
                           encoding="utf-8", errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise PhoneError("the phone did not answer in time") from exc
    if r.returncode != 0:
        raise PhoneError((r.stderr or r.stdout).strip() or "adb failed")
    return r.stdout


def devices() -> List[dict]:
    out = []
    for line in _adb(["devices", "-l"]).splitlines()[1:]:
        parts = line.split()
        if len(parts) < 2:
            continue
        model = next((p[6:] for p in parts if p.startswith("model:")), "")
        out.append({"serial": parts[0], "state": parts[1], "model": model.replace("_", " ")})
    return out


def pick(serial: Optional[str]) -> str:
    """The phone to talk to. Never guesses between two."""
    if serial:
        if not _SERIAL.match(serial):
            raise PhoneError("not a valid phone serial")
        return serial
    ready = [d for d in devices() if d["state"] == "device"]
    if not ready:
        raise PhoneError("no phone connected (cable, USB debugging, 'allow' on the phone)")
    if len(ready) > 1:
        raise PhoneError("several phones connected: choose one with --serial "
                         + ", ".join(d["serial"] for d in ready))
    return ready[0]["serial"]


def shell_for(serial: str) -> Shell:
    return lambda cmd: _adb(["-s", serial, "shell", cmd])


# -- reading -----------------------------------------------------------------

def read_setting(sh: Shell, ns: str, key: str) -> Optional[str]:
    """The value, or None when the phone has never set it."""
    v = sh(f"settings get {ns} {key}").strip()
    return None if v in ("", "null") else v


def battery(sh: Shell) -> dict:
    """What the phone says about its battery. A missing line stays None."""
    txt = sh("dumpsys battery")

    def num(name: str) -> Optional[int]:
        m = re.search(rf"^\s*{re.escape(name)}:\s*(-?\d+)\s*$", txt, re.M)
        return int(m.group(1)) if m else None
    temp, health = num("temperature"), num("health")
    asoc = re.search(r"mSavedBatteryAsoc:\s*\[?(\d{1,3})\b", txt)
    cycles = re.search(r"cycle count:\s*([1-9]\d*)", txt, re.I)
    plugged = [n for n in ("AC", "USB", "Wireless", "Dock")
               if re.search(rf"^\s*{n} powered:\s*true", txt, re.M)]
    return {
        "level": num("level"),
        "temp_c": None if temp is None else temp / 10,
        "voltage_mv": num("voltage"),
        "charging": num("status") == 2,
        "plugged": plugged,
        "health": {2: "good", 3: "overheat", 4: "dead", 5: "over_voltage", 7: "cold"}.get(health),
        "capacity_left_pct": int(asoc.group(1)) if asoc and 0 < int(asoc.group(1)) <= 100 else None,
        "cycles": int(cycles.group(1)) if cycles else None,
    }


def identity(sh: Shell) -> dict:
    prop = lambda k: sh(f"getprop {k}").strip()  # noqa: E731
    return {"brand": prop("ro.product.manufacturer").lower(), "model": prop("ro.product.model"),
            "android": prop("ro.build.version.release"),
            "security_patch": prop("ro.build.version.security_patch")}


def patch_age_days(patch: str, today: Optional[_dt.date] = None) -> Optional[int]:
    try:
        return ((today or _dt.date.today()) - _dt.date.fromisoformat(patch)).days
    except ValueError:
        return None


# -- the plan ----------------------------------------------------------------

def _good(item: dict, value: Optional[str]) -> Optional[bool]:
    """True / False, or None when this value means nothing on this phone."""
    if value is None:
        return {"ok": True, "unset": False}.get(item["absent"])
    if "max" in item:
        try:
            return 0 <= int(value) <= item["max"]
        except ValueError:
            return None
    return value in item["ok"]


def plan(sh: Shell, brand: str) -> List[dict]:
    """One step per setting that exists on this phone. Reads only."""
    steps = []
    for it in catalog():
        if it.get("brand") and it["brand"] != brand:
            continue
        cond = it.get("only_if")
        if cond and read_setting(sh, cond["ns"], cond["key"]) != cond["value"]:
            continue
        now = {k: read_setting(sh, it["ns"], k) for k in it["keys"]}
        goods = [_good(it, v) for v in now.values()]
        if all(g is None for g in goods):
            if all(v is None for v in now.values()):
                continue            # this phone does not have it
            state = UNREAD
        elif all(g is not False for g in goods):
            state = OK
        elif "target" not in it:
            state = MANUAL
        else:
            state = FIX if it["level"] == "recommended" else CHOICE
        steps.append({"id": it["id"], "group": it["group"], "ns": it["ns"], "now": now,
                      "target": it.get("target"), "state": state, "level": it["level"],
                      "title": it["title"], "why": it["why"]})
    return steps


# -- applying ----------------------------------------------------------------

def _journal(serial: str) -> Path:
    # the file name does not carry the phone's serial number
    return MACMON_DIR / "phones" / (hashlib.sha256(serial.encode()).hexdigest()[:16] + ".json")


def _load(serial: str) -> Dict[str, Optional[str]]:
    try:
        return json.loads(_journal(serial).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def _save(serial: str, data: Dict[str, Optional[str]]) -> None:
    p = _journal(serial)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    os.replace(tmp, p)


def _write(sh: Shell, ns: str, key: str, value: Optional[str]) -> bool:
    """Write (or unset) then re-read. True only if the phone really holds the value."""
    if value is None:
        sh(f"settings delete {ns} {key}")
    else:
        if not _VALUE.match(value):
            return False            # never pass an odd value to the phone's shell
        sh(f"settings put {ns} {key} {value}")
    return read_setting(sh, ns, key) == value


def apply(serial: str, sh: Shell, steps: List[dict], also: Optional[List[str]] = None) -> List[dict]:
    """Apply the recommended steps, plus the choices named in ``also``."""
    also = also or []
    saved, done = _load(serial), []
    for s in steps:
        if not (s["state"] == FIX or (s["state"] == CHOICE and s["id"] in also)):
            continue
        for k, v in s["now"].items():
            saved.setdefault(f"{s['ns']}/{k}", v)       # the FIRST value ever seen wins
        _save(serial, saved)                            # saved before anything is written
        try:
            ok = all([_write(sh, s["ns"], k, s["target"]) for k in s["now"]])
            err = None if ok else "the phone kept its own value"
        except PhoneError as exc:
            ok, err = False, str(exc)
        done.append({"id": s["id"], "ok": ok, "error": err, "title": s["title"]})
    return done


def undo(serial: str, sh: Shell) -> List[dict]:
    """Put every changed setting back. What fails stays in the journal."""
    saved, out = _load(serial), []
    for full, value in list(saved.items()):
        ns, key = full.split("/", 1)
        try:
            ok = _write(sh, ns, key, value)
        except PhoneError:
            ok = False
        if ok:
            saved.pop(full)
        out.append({"setting": full, "ok": ok})
    _save(serial, saved)
    return out


def allow_app(sh: Shell) -> bool:
    """Let the AegisForge app change these settings itself, without a computer."""
    sh(f"pm grant {APP_ID} android.permission.WRITE_SECURE_SETTINGS")
    return "WRITE_SECURE_SETTINGS: granted=true" in sh(f"dumpsys package {APP_ID}")


# -- command line ------------------------------------------------------------

def _lang() -> str:
    return "fr" if (os.environ.get("LC_ALL") or os.environ.get("LANG") or "").lower().startswith("fr") else "en"


def run_phone(serial: Optional[str] = None, do_apply: bool = False, also: Optional[List[str]] = None,
              do_undo: bool = False, allow: bool = False, json_out: bool = False) -> int:
    from macmon_core.utils import console
    try:
        serial = pick(serial)
        sh = shell_for(serial)
        if allow:
            ok = allow_app(sh)
            console.print("The app can now apply the settings itself." if ok else "The phone refused.")
            return 0 if ok else 1
        if do_undo:
            res = undo(serial, sh)
            if json_out:
                print(json.dumps(res))
            else:
                console.print(f"{sum(r['ok'] for r in res)}/{len(res)} settings put back."
                              if res else "Nothing to put back.")
            return 0 if all(r["ok"] for r in res) else 1
        who, bat = identity(sh), battery(sh)
        steps = plan(sh, who["brand"])
        if also:
            unknown = set(also) - {s["id"] for s in steps}
            if unknown:
                raise PhoneError("not a setting of this phone: " + ", ".join(sorted(unknown)))
        applied = apply(serial, sh, steps, also) if do_apply else []
        if applied:
            steps = plan(sh, who["brand"])
    except PhoneError as exc:
        if json_out:
            print(json.dumps({"error": str(exc)}))
        else:
            console.print(f"[yellow]{exc}[/yellow]")
        return 2
    age = patch_age_days(who["security_patch"])
    if json_out:
        print(json.dumps({"phone": who, "patch_age_days": age, "battery": bat,
                          "steps": steps, "applied": applied}, ensure_ascii=False))
        return 0 if all(a["ok"] for a in applied) else 1
    lang = _lang()
    dash = lambda v, u="": "--" if v is None else f"{v}{u}"  # noqa: E731
    console.print(f"\n  [bold]{who['model']}[/bold]  Android {who['android']}  security patch "
                  f"{who['security_patch'] or '--'}" + (f" ({age} days)" if age is not None else ""))
    console.print(f"  battery {dash(bat['level'], '%')}  {dash(bat['temp_c'], ' °C')}  "
                  f"health {dash(bat['health'])}  capacity left {dash(bat['capacity_left_pct'], '%')}\n")
    mark = {OK: "[green]ok    [/green]", FIX: "[yellow]to fix[/yellow]", CHOICE: "[cyan]choice[/cyan]",
            MANUAL: "[yellow]by hand[/yellow]", UNREAD: "[dim]--    [/dim]"}
    for s in steps:
        cur = ", ".join(str(v) if v is not None else "default" for v in s["now"].values())
        line = f"  {mark[s['state']]} {s['title'][lang]}  [dim]{s['id']} = {cur}"
        console.print(line + (f" -> {s['target']}" if s["state"] in (FIX, CHOICE) else "") + "[/dim]")
        if s["state"] != OK:
            console.print(f"         [dim]{s['why'][lang]}[/dim]")
    for a in applied:
        console.print(f"  {'[green]applied[/green]' if a['ok'] else '[red]refused[/red]'} {a['title'][lang]}"
                      + (f" -- {a['error']}" if a["error"] else ""))
    if not do_apply:
        console.print("\n  Nothing was changed. --apply fixes the yellow lines, --with ID adds a choice, "
                      "--undo puts everything back.\n")
    return 0 if all(a["ok"] for a in applied) else 1
