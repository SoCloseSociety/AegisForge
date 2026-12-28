"""Graphics cards: load, memory, temperature, and a card that disappeared.

NVIDIA through ``nvidia-smi`` (Linux and Windows), AMD through sysfs (Linux).
Read-only. The temperature line is the one the card reports for itself, never a
guess: a card slows down at its own limit. A laptop card that is powered off is
left asleep: asking it for its temperature would wake it up.
"""
from __future__ import annotations

import glob
import os
import re
import shutil
import subprocess

from .platform_compat import IS_LINUX, IS_WINDOWS, no_window

_FIELDS = ("index", "name", "utilization.gpu", "memory.used", "memory.total", "temperature.gpu",
           "clocks_throttle_reasons.hw_thermal_slowdown", "clocks_throttle_reasons.sw_thermal_slowdown")
DEFAULT_LIMIT = 90.0        # only when the card does not say where it slows down
NEAR = 5.0                  # "hot" starts this many degrees under the limit


def _num(v) -> float | None:
    try:
        return float(str(v).strip())
    except (TypeError, ValueError):
        return None


def _smi() -> str | None:
    exe = shutil.which("nvidia-smi")
    if not exe and IS_WINDOWS:
        p = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "nvidia-smi.exe")
        exe = p if os.path.isfile(p) else None
    return exe


def _run(argv: list[str], timeout: float = 8) -> tuple[int, str]:
    try:
        r = subprocess.run(argv, capture_output=True, text=True, errors="replace", timeout=timeout,
                           stdin=subprocess.DEVNULL, **no_window())
        return r.returncode, r.stdout
    except (OSError, subprocess.SubprocessError):
        return -1, ""


def nvidia_asleep(root: str = "/") -> bool:
    """Every NVIDIA card of this Linux machine is powered down (hybrid laptop)."""
    states = []
    for d in glob.glob(os.path.join(root, "sys/bus/pci/devices/*")):
        try:
            with open(os.path.join(d, "vendor")) as v, open(os.path.join(d, "class")) as c:
                if v.read().strip() != "0x10de" or not c.read().startswith("0x03"):
                    continue
            with open(os.path.join(d, "power/runtime_status")) as s:
                states.append(s.read().strip())
        except OSError:
            continue
    return bool(states) and all(s == "suspended" for s in states)


def parse_nvidia(text: str) -> list[dict]:
    """CSV rows of ``nvidia-smi --query-gpu`` (a card lost by the driver has no figures)."""
    out = []
    for line in text.splitlines():
        f = [x.strip() for x in line.split(",")]
        if len(f) < len(_FIELDS) or not f[0].isdigit():
            continue
        # a comma inside the name would shift the row: read the figures from the right
        tail = f[-(len(_FIELDS) - 2):]
        used, total = _num(tail[1]), _num(tail[2])
        out.append({"i": int(f[0]), "name": ", ".join(f[1:len(f) - len(tail)]), "util": _num(tail[0]),
                    "used_gb": round(used * 1.048576 / 1000, 1) if used is not None else None,
                    "total_gb": round(total * 1.048576 / 1000, 1) if total is not None else None,
                    "temp": _num(tail[3]), "limit": None,
                    "slowed": any(x.lower() == "active" for x in tail[4:6])})
    return out


def parse_limits(text: str) -> list[float | None]:
    """Slowdown temperature of each card, in order, from ``nvidia-smi -q -d TEMPERATURE``."""
    out = []
    for block in re.split(r"(?m)^GPU [0-9A-Fa-f]+:", text)[1:]:
        m = re.search(r"GPU Slowdown Temp\s*:\s*(\d+)", block)
        out.append(float(m.group(1)) if m else None)
    return out


def _amd(root: str = "/") -> list[dict]:
    def rd(p):
        try:
            with open(p) as fh:
                return fh.read().strip()
        except OSError:
            return None
    out = []
    for d in sorted(glob.glob(os.path.join(root, "sys/class/drm/card[0-9]*/device"))):
        if rd(os.path.join(d, "vendor")) != "0x1002" or rd(os.path.join(d, "power/runtime_status")) == "suspended":
            continue
        used, total = _num(rd(d + "/mem_info_vram_used")), _num(rd(d + "/mem_info_vram_total"))
        if not total:
            continue
        hw = (glob.glob(d + "/hwmon/hwmon*") or [""])[0]
        temp, crit = _num(rd(hw + "/temp1_input")), _num(rd(hw + "/temp1_crit"))
        out.append({"i": len(out), "name": rd(d + "/product_name") or "AMD GPU", "util": _num(rd(d + "/gpu_busy_percent")),
                    "used_gb": round((used or 0) / 1e9, 1), "total_gb": round(total / 1e9, 1),
                    "temp": temp / 1000 if temp is not None else None, "limit": crit / 1000 if crit else None,
                    "slowed": False})
    return out


def cards(run=_run, root: str = "/") -> list[dict] | None:
    """Every card; [] when there is none, None when the driver is there but does not answer."""
    amd = _amd(root) if IS_LINUX else []
    exe = _smi()
    if not exe or (IS_LINUX and nvidia_asleep(root)):
        return amd
    rc, out = run([exe, "--query-gpu=" + ",".join(_FIELDS), "--format=csv,noheader,nounits"])
    nv = parse_nvidia(out)
    if rc != 0 and not nv:
        return amd or None
    if any((c["temp"] or 0) >= 70 for c in nv):          # the limits only matter to a warm card
        limits = parse_limits(run([exe, "-q", "-d", "TEMPERATURE"])[1])
        if len(limits) == len(nv):
            for c, lim in zip(nv, limits):
                c["limit"] = lim
    for c in amd:
        c["i"] += len(nv)
    return nv + amd


def level(c: dict) -> int:
    """0 fine, 1 close to the limit or already slowed by heat, 2 at the limit."""
    if c.get("temp") is None:
        return 0
    lim = c.get("limit") or DEFAULT_LIMIT
    if c["temp"] >= lim - 1:
        return 2
    return 1 if c.get("slowed") or c["temp"] >= lim - NEAR else 0


def record(found: list[dict]) -> list[list]:
    """Compact sample field: [[name, load %, temperature, used GB, total GB, level], ...]."""
    return [[c["name"].replace("NVIDIA ", "").replace("GeForce ", ""), c["util"], c["temp"], c["used_gb"], c["total_gb"],
             level(c)] for c in found]


def watch(found: list[dict] | None, st: dict) -> list[tuple[str, str, str, int]]:
    """Alerts as (key, title, message, cooldown). ``st`` remembers the streaks: a
    figure must hold for two samples, one odd reading rings nothing."""
    out = []
    seen = int(st.get("n") or 0)
    n = len(found or [])
    gone = st["gone"] = int(st.get("gone") or 0) + 1 if n < seen else 0
    if n >= seen:
        st["n"] = n
    if gone >= 2:
        out.append(("gpu_lost", "graphics card lost", f"{n} of {seen} graphics card(s) answer. A restart usually brings it back.",
                    21600))
        if gone >= 1440:                       # a day later this is the new normal (card removed on purpose)
            st["n"], st["gone"] = n, 0
    hot = {}
    for c in found or []:
        lvl = level(c)
        if not lvl:
            continue
        key = str(c["i"])
        hot[key] = int((st.get("hot") or {}).get(key, 0)) + 1
        if hot[key] >= 2:
            what = "graphics card too hot" if lvl == 2 or c.get("slowed") else "graphics card hot"
            out.append((f"gpu_hot:{key}", what, f"{c['name']} is at {c['temp']:.0f} C (it slows down at "
                        f"{c.get('limit') or DEFAULT_LIMIT:.0f} C).", 1800))
    st["hot"] = hot
    return out


def health_rows(found: list[dict] | None) -> list[dict]:
    if found is None:
        return [{"name": "Graphics Cards", "status": "warn", "detail": "the driver does not answer",
                 "fix_hint": "Run `nvidia-smi`; restart the machine if it reports an error", "value": 0}]
    rows = []
    for c in found:
        parts = []
        if c["temp"] is not None:
            parts.append(f"{c['temp']:.0f} C" + (f" (slows down at {c['limit']:.0f})" if c["limit"] else ""))
        if c["util"] is not None:
            parts.append(f"{c['util']:.0f}% busy")
        if c["total_gb"]:
            parts.append(f"{c['used_gb']:.1f}/{c['total_gb']:.1f} GB memory")
        rows.append({"name": f"Graphics Card {c['i']}", "status": ("pass", "warn", "fail")[level(c)],
                     "detail": f"{c['name']}: " + (", ".join(parts) or "no figures"),
                     "fix_hint": "Check the airflow around the card and its dust filters", "value": c["temp"]})
    return rows
