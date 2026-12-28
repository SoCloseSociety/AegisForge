"""AegisForge -- the "Appareils" view (Sentinel OS Intrus lane): a READ of the Intrus daemon's
files. The daemon (root, sentinel-intrus.service) writes them; Aegis only reads, sanitises and
serves them through the GET-only loopback server (``/api/intrus``).

Decisions (connu / ignorer / bloquer / autoriser) are NOT made here: every row carries a
``sentinel-intrus:`` link that the native Sentinel window hands to the system
(x-scheme-handler), which opens the native decision window; that window re-reads the device
from the daemon's files and elevates through pkexec tiers. The page stays read-only.

Paths are overridable for the test bench (``SOS_INTRUS_STATE`` / ``SOS_INTRUS_RUN``).
"""
from __future__ import annotations

import json
import os
import re
import time

_MAC = re.compile(r"^[0-9a-f]{2}(:[0-9a-f]{2}){5}$")
_ID = re.compile(r"^[0-9a-f]{12}$")
_STATUS = ("owner", "trusted", "known", "new", "ignored", "blocked")
_LEVELS = ("ok", "info", "low", "medium", "high", "critical")


def _dirs():
    return (os.environ.get("SOS_INTRUS_STATE", "/var/lib/sentinel-intrus"),
            os.environ.get("SOS_INTRUS_RUN", "/run/sentinel-intrus"))


def _load(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            v = json.load(f)
        return v if isinstance(v, type(default)) else default
    except (OSError, ValueError):
        return default


def _txt(v, n=96):
    s = "".join(ch for ch in str(v or "") if ch.isprintable())
    return s.strip()[:n]


def _device(d: dict, now: float) -> dict | None:
    mac = str(d.get("mac", "")).lower()
    if not _MAC.match(mac):
        return None
    status = d.get("status") if d.get("status") in _STATUS else "known"
    flags = [_txt(x, 40) for x in (d.get("flags") or [])][:4]
    last = int(d.get("last_seen") or 0)
    ips = [_txt(x, 45) for x in (d.get("ips") or [])][:4]
    bucket = "suspicious" if flags else ("new" if status == "new" else status)
    return {
        "mac": mac, "ips": ips, "ip": ips[0] if ips else "",
        "name": _txt(d.get("hostname") or d.get("vendor") or mac, 48),
        "vendor": _txt(d.get("vendor"), 48), "hostname": _txt(d.get("hostname"), 48),
        "status": status, "bucket": bucket, "flags": flags, "private": bool(d.get("private")),
        "first_seen": int(d.get("first_seen") or 0), "last_seen": last,
        "age_s": max(0, int(now - last)) if last else None,
        "sources": [_txt(x, 12) for x in (d.get("sources") or [])][:6],
        "decide": "sentinel-intrus:decide?kind=lan&id=" + mac,
    }


_ORDER = {"suspicious": 0, "new": 1, "blocked": 2, "owner": 3, "trusted": 4, "known": 5, "ignored": 6}


def intrus_dict(limit_alerts: int = 30) -> dict:
    state, run = _dirs()
    now = time.time()
    inv = _load(os.path.join(state, "inventory.json"), {})
    status = _load(os.path.join(run, "status.json"), {})
    devices = [x for x in (_device(d, now) for d in (inv.get("devices") or {}).values()
                           if isinstance(d, dict)) if x]
    devices.sort(key=lambda x: (_ORDER.get(x["bucket"], 9), -(x["last_seen"] or 0)))
    alerts = []
    try:
        with open(os.path.join(state, "alerts.jsonl"), encoding="utf-8") as f:
            lines = f.readlines()[-limit_alerts:]
    except OSError:
        lines = []
    for line in reversed(lines):
        try:
            a = json.loads(line)
        except ValueError:
            continue
        if not isinstance(a, dict) or not _ID.match(str(a.get("id", ""))):
            continue
        lvl = a.get("level") if a.get("level") in _LEVELS else "info"
        alerts.append({"id": a["id"], "ts": int(a.get("ts") or 0), "level": lvl, "kind": _txt(a.get("kind"), 40),
                       "title": _txt(a.get("title")), "body": _txt(a.get("body"), 400),
                       "decide": ("sentinel-intrus:alert?id=" + a["id"]) if a.get("actions") else ""})
    counts = {k: 0 for k in ("suspicious", "new", "known", "trusted", "owner", "blocked", "ignored")}
    for d in devices:
        counts[d["bucket"]] = counts.get(d["bucket"], 0) + 1
    level = status.get("level") if status.get("level") in _LEVELS else ("ok" if status else "unknown")
    age = int(now - status.get("ts", 0)) if status.get("ts") else None
    return {
        "available": bool(inv or status),
        "level": level, "summary": _txt(status.get("summary"), 160),
        "stale": age is None or age > 180, "age_s": age,
        "learning": bool(status.get("learning")), "learning_until": int(status.get("learning_until") or 0),
        "counts": counts, "total": len(devices),
        "usb_blocked": int((status.get("counts") or {}).get("usb_blocked") or 0),
        "sources_blocked": int((status.get("counts") or {}).get("sources_blocked") or 0),
        "components": {_txt(k, 24): _txt(v, 12) for k, v in (status.get("components") or {}).items()},
        "inbound_top": [{"src": _txt(r.get("src"), 45), "count": int(r.get("count") or 0),
                         "ports": [_txt(x, 8) for x in (r.get("ports") or [])][:12]}
                        for r in (status.get("inbound_top") or []) if isinstance(r, dict)][:10],
        "devices": devices[:400], "alerts": alerts,
        "protection": _protection(status),
    }


def _protection(status: dict) -> dict:
    """Les deux protections posees COUPEES (politique livree 20/11) et leur interrupteur. Les
    liens n'ouvrent que la fenetre native, qui explique puis demande un clic (activer) ou le mot
    de passe (couper) : la page reste en lecture seule."""
    prot = status.get("protection") if isinstance(status.get("protection"), dict) else {}
    comp = status.get("components") if isinstance(status.get("components"), dict) else {}
    out = {}
    for what in ("usb", "scan"):
        on = prot.get(what) is True
        out[what] = {"on": on, "known": what in prot,
                     "toggle": "sentinel-intrus:protect?what=%s&on=%d" % (what, 0 if on else 1)}
    out["usb"]["absent"] = comp.get("usbguard") == "absent"
    return out
