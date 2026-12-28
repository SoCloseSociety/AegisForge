"""Settings that follow the machine.

One fixed threshold cannot fit both an 8 GB laptop and a 64 GB workstation: the
first would never be warned in time, the second is warned all day about figures
that are normal for it. ``profile`` derives the alert lines from what the
machine really has (cores, memory, swap, system disk); ``workers`` says how many
threads a scan may use. Nothing here changes the machine itself.

Order of precedence (see ``sentinel._conf``): built-in defaults, then this
profile, then the machine policy file, then the user's sentinel.conf. A value
somebody wrote always wins, and ``"autotune": false`` turns the profile off.
"""
from __future__ import annotations

import os

GB = 1e9


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def hardware() -> dict:
    """{"cores", "ram_gb", "swap_gb", "disk_gb"}; a figure that cannot be read is 0."""
    import psutil
    from .platform_compat import root_disk_path
    out = {"cores": psutil.cpu_count() or 1, "ram_gb": 0.0, "swap_gb": 0.0, "disk_gb": 0.0}
    for key, read in (("ram_gb", lambda: psutil.virtual_memory().total), ("swap_gb", lambda: psutil.swap_memory().total),
                      ("disk_gb", lambda: psutil.disk_usage(root_disk_path()).total)):
        try:
            out[key] = round(read() / GB, 1)
        except Exception:
            pass
    return out


def profile(hw: dict | None = None) -> dict:
    """Alert lines for this machine. An unreadable figure leaves its defaults alone."""
    hw = hw or hardware()
    cores, ram, swap, disk = max(1, int(hw["cores"])), hw["ram_gb"], hw["swap_gb"], hw["disk_gb"]
    out = {
        # a parallel build or test run starts a few programs per core: that is work, not a swarm
        "swarm_headless_min": max(8, 2 * cores), "swarm_headless_growth": max(8, 3 * cores // 2),
        "swarm_headless_max": max(40, 5 * cores), "swarm_min": max(24, 4 * cores), "swarm_growth": max(12, 2 * cores),
    }
    if ram:
        spare = _clamp(ram * 0.08, 0.7, 4.0)           # memory that must stay free, in GB
        pct = round(_clamp(100.0 * (1 - spare / ram), 88.0, 95.0), 1)
        used = round(_clamp(ram * 0.35, 2.0, 24.0), 1)
        out.update({
            "ram_pct": pct, "ram_critical": round(pct - 2.0, 1), "swap_used_gb": used,
            # a swap file that grows on demand (macOS) reports a small total: never below the memory rule
            "swap_critical_gb": round(max(used * 4 / 3, 0.8 * swap), 1),
            "ai_fleet": int(_clamp(ram / 2.5, 12, 40)), "ollama_gb": round(max(2.0, ram * 0.08), 1),
            "vm_gb": round(max(4.0, ram * 0.15), 1), "guard_rss_gb": round(max(4.0, ram * 0.12), 1),
        })
    if disk:
        out["disk_free_gb"] = round(_clamp(disk * 0.05, 5.0, 25.0), 1)
    return out


def workers(limit: int = 16) -> int:
    """Threads for a disk scan: they mostly wait for the disk, so more than the
    cores, but fewer when the machine is already loaded (never under 2)."""
    cores = os.cpu_count() or 2
    try:
        busy = os.getloadavg()[0] / cores
    except (AttributeError, OSError):
        busy = 0.0
    return int(_clamp(cores * (2.0 if busy < 0.7 else 1.0 if busy < 1.5 else 0.5), 2, limit))
