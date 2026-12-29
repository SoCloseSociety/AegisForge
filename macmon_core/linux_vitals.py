"""Linux vitals the generic psutil figures get wrong or do not have.

* Volumes: every real local filesystem ONCE (bind mounts and btrfs subvolumes
  of one device are one volume) plus a tmpfs /tmp, with space AND inodes: a
  filesystem whose inode table is full refuses every new file while ``df``
  still shows free gigabytes.
* PSI (/proc/pressure): the time tasks really spent stalled. A large but idle
  swap costs nothing; a high memory "full" stall is an emergency at any size.
* zram: swap that lives in RAM, compressed, never on a disk.

Read-only, stdlib only, ``root`` / ``statvfs`` injectable for the tests.
"""
from __future__ import annotations

import glob
import os
import re
import time

REAL_FS = {"ext2", "ext3", "ext4", "xfs", "btrfs", "f2fs", "zfs", "bcachefs", "jfs", "exfat", "ntfs", "ntfs3",
           "vfat", "fuseblk"}
_SKIP_MOUNTS = ("/boot", "/snap", "/efi")
_REMOVABLE = ("/media", "/run/media", "/mnt")
GB = 1e9

DEFAULTS = {
    "vol_used_pct": 95.0,           # space: alert from this used % ...
    "vol_critical_pct": 98.0,       # ... critical from this one
    "inode_pct": 85.0,              # inodes: same two steps
    "inode_critical_pct": 95.0,
    "vol_hysteresis_pct": 5.0,      # an alert clears only this many points lower
    "psi_mem_full": 5.0,            # memory stall (% of the last minute ALL tasks waited): warning
    "psi_mem_full_critical": 20.0,  # ... critical
    "psi_cpu_some": 60.0,           # processor wait (% of the last minute): under it a high load is not an alert
    "psi_mem_some": 20.0,           # at least one task waited: also counts as pressure
}


def _read(root: str, path: str) -> str:
    try:
        with open(os.path.join(root, path.lstrip("/")), encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return ""


def _under(path: str, tops) -> bool:
    return any(path == t or path.startswith(t + "/") for t in tops)


# ── Volumes ──────────────────────────────────────────────────────────────

def _mounts(root: str) -> dict:
    """{mountpoint: (key, fs root, fstype, read-only)}; a later mount on the
    same point hides the earlier one, exactly as the kernel does."""
    out = {}
    for line in _read(root, "/proc/self/mountinfo").splitlines():
        left, _, right = line.partition(" - ")
        a, b = left.split(), right.split()
        if len(a) < 6 or len(b) < 2:
            continue
        mp = re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), a[4])
        fs, src = b[0], b[1]
        # one key per DEVICE: st_dev differs between btrfs subvolumes, zfs datasets share a pool
        key = src if src.startswith("/dev/") else src.split("/")[0] if fs == "zfs" else a[2]
        out[mp] = (key, a[3], fs, "ro" in a[5].split(","))
    return out


def volumes(root: str = "/", statvfs=None) -> list[dict]:
    """Every real local volume once, plus a tmpfs /tmp. Network filesystems are
    left out: a dead server would hang the sampler."""
    groups: dict = {}
    for mp, (key, fsroot, fs, ro) in _mounts(root).items():
        tmp = mp == "/tmp" and fs == "tmpfs"
        if not (fs in REAL_FS or tmp or mp == "/") or _under(mp, _SKIP_MOUNTS):
            continue
        groups.setdefault(key, []).append((mp != "/", fsroot != "/", len(mp), mp, fs, ro, tmp))
    out = []
    for mounts in groups.values():
        mounts = [m for m in sorted(mounts) if os.path.isdir(os.path.join(root, m[3].lstrip("/")))]
        if not mounts or all(m[5] for m in mounts):      # read-only media cannot fill up
            continue
        mp, fs, tmp = mounts[0][3], mounts[0][4], mounts[0][6]
        try:
            v = (statvfs or os.statvfs)(os.path.join(root, mp.lstrip("/")))
        except OSError:
            continue
        if not v.f_blocks:
            continue
        used, avail = v.f_blocks - v.f_bfree, v.f_bavail
        also = [m[3] for m in mounts[1:]]
        out.append({
            "mp": mp, "also": also, "fs": fs, "tmpfs": tmp, "removable": _under(mp, _REMOVABLE),
            "label": f"{mp} (+ /home)" if "/home" in also else mp,
            "total": v.f_blocks * v.f_frsize, "free": avail * v.f_frsize,
            "used_pct": round(100.0 * used / max(1, used + avail), 1),          # what df prints
            # btrfs / vfat report no inode table: there is nothing to run out of
            "inode_pct": round(100.0 * (v.f_files - v.f_favail) / v.f_files, 1) if v.f_files else None,
            "inodes_free": v.f_favail if v.f_files else None,
        })
    return sorted(out, key=lambda v: v["mp"])


def _num(cfg: dict, key: str, default: float) -> float:
    try:
        return float(cfg.get(key, default))
    except (TypeError, ValueError):
        return default


def _floor_gb(v: dict, cfg: dict) -> float:
    """Free space under which a volume is low: ``disk_free_gb`` for the system
    volume, never more than a tenth of the size of any other one."""
    base = _num(cfg, "disk_free_gb", 15.0)
    return base if v["mp"] == "/" else min(base, v["total"] / GB * 0.10)


def _level(value: float, warn: float, crit: float) -> int:
    return 2 if value >= crit else 1 if value >= warn else 0


def low_volumes(vols: list[dict], cfg: dict, prev: dict | None = None) -> dict:
    """{"<mountpoint>|space" or "|inodes": level}, level 1 = low, 2 = critical.

    ``prev`` is the previous answer: a level is entered at its threshold and
    left only ``vol_hysteresis_pct`` points lower, so a volume hovering on the
    line does not alert again and again."""
    prev = prev if isinstance(prev, dict) else {}
    c = {k: _num(cfg, k, d) for k, d in DEFAULTS.items()}
    hyst, out = c["vol_hysteresis_pct"], {}
    for v in vols:
        if v["removable"]:                 # a full backup disk is not an incident
            continue

        def space(ease: float) -> int:
            lvl = _level(v["used_pct"], c["vol_used_pct"] - ease, c["vol_critical_pct"] - ease)
            if not v["tmpfs"]:
                free, floor = v["free"] / GB, _floor_gb(v, cfg) * (1.2 if ease else 1.0)
                lvl = max(lvl, 2 if free < floor / 5 else 1 if free < floor else 0)
            return lvl

        def inodes(ease: float) -> int:
            return _level(v["inode_pct"], c["inode_pct"] - ease, c["inode_critical_pct"] - ease)

        for kind, fn in (("space", space),) + ((("inodes", inodes),) if v["inode_pct"] is not None else ()):
            key = f"{v['mp']}|{kind}"
            try:
                was = int(prev.get(key, 0))
            except (TypeError, ValueError):
                was = 0
            lvl = max(fn(0.0), min(was, fn(hyst)))
            if lvl:
                out[key] = lvl
    return out


def tightest(vols: list[dict], low: dict | None = None) -> dict | None:
    """The disk really closest to full: a low one first, then the highest used %."""
    disks = [v for v in vols if not v["tmpfs"] and not v["removable"]]
    return max(disks, key=lambda v: ((low or {}).get(f"{v['mp']}|space", 0), v["used_pct"]), default=None)


def record(vols: list[dict], low: dict) -> dict:
    """The sample fields: which disk the free figure is about, every volume, what is low."""
    v = tightest(vols, low)
    if not v:
        return {}
    return {"disk_free_gb": round(v["free"] / GB, 1), "disk_vol": v["label"], "disk_pct": v["used_pct"],
            "vols": [[x["mp"], round(x["free"] / GB, 1), x["used_pct"], x["inode_pct"], x["label"]] for x in vols],
            "vol_low": [[x["mp"], kind, low[f"{x['mp']}|{kind}"]] for x in vols for kind in ("space", "inodes")
                        if f"{x['mp']}|{kind}" in low]}


def space_hint(mp: str, home: str | None = None) -> str:
    """What frees space on THIS volume: cleaning ~/.cache does nothing for a
    full / when /home is another disk."""
    try:
        same = os.stat(mp).st_dev == os.stat(home or os.path.expanduser("~")).st_dev
    except OSError:
        same = False
    if same:
        return "Run `aegis clean --all` or `aegis gc --all`"
    if mp == "/":
        return "`sudo apt clean`, `sudo journalctl --vacuum-time=14d`, `sudo apt autoremove`; `aegis bigfiles /`"
    return f"See what fills it: `aegis bigfiles {mp}`"


def health_rows(vols: list[dict], cfg: dict | None = None) -> list[dict]:
    """One space row per volume, one inode row for all of them."""
    cfg = cfg or {}
    low, rows = low_volumes(vols, cfg), []
    for v in vols:
        lvl = low.get(f"{v['mp']}|space", 0)
        rows.append({"name": "Disk Free Space" if v["mp"] == "/" else f"Disk Free {v['mp']}",
                     "status": ("pass", "warn", "fail")[lvl],
                     "detail": f"{v['free'] / 1024 ** 3:.1f} GB free on {v['label']} ({v['used_pct']:.0f}% used"
                               + (", in RAM)" if v["tmpfs"] else ")"),
                     "fix_hint": space_hint(v["mp"]), "value": v["free"] / 1024 ** 3})
    counted = [v for v in vols if v["inode_pct"] is not None]
    if counted:
        worst = max(counted, key=lambda v: v["inode_pct"])
        lvl = max([low.get(f"{v['mp']}|inodes", 0) for v in counted])
        rows.append({"name": "Inodes (file count)", "status": ("pass", "warn", "fail")[lvl],
                     "detail": f"{worst['label']}: {worst['inode_pct']:.0f}% used, {worst['inodes_free']:,} files left",
                     "fix_hint": f"Too many small files on {worst['mp']} (space may still look free): "
                                 f"`du --inodes -xd1 {worst['mp']} | sort -n | tail`",
                     "value": worst["inode_pct"]})
    return rows


# ── Pressure (PSI) and zram ──────────────────────────────────────────────

def psi(root: str = "/") -> dict:
    """{"memory": {"some": avg60, "full": avg60}, "io": ..., "cpu": ...};
    empty when the kernel has no PSI (or it is off: ``psi=0``)."""
    out = {}
    for res in ("memory", "io", "cpu"):
        vals = {m[0]: float(m[1]) for m in re.findall(r"^(some|full)\b.*?avg60=([\d.]+)",
                                                      _read(root, f"/proc/pressure/{res}"), re.M)}
        if vals:
            out[res] = {"some": vals.get("some", 0.0), "full": vals.get("full", 0.0)}
    return out


def busiest(root: str = "/", key: str = "io", sample_s: float = 0.5, top: int = 3) -> list[str]:
    """The programs that use the disk (or the processor) most right now, by name."""
    def read() -> dict:
        out: dict = {}
        for d in glob.glob(os.path.join(root, "proc/[0-9]*")):
            pid = os.path.basename(d)
            stat = _read(root, f"/proc/{pid}/stat")
            name, rest = stat[stat.find("(") + 1:stat.rfind(")")], stat[stat.rfind(")") + 2:].split()
            if len(rest) < 13:
                continue
            if key == "io":
                got = re.findall(r"^(?:read|write)_bytes: (\d+)", _read(root, f"/proc/{pid}/io"), re.M)
                val = sum(map(int, got))
            else:
                val = int(rest[11]) + int(rest[12])
            out[pid] = (name, val)
        return out
    before = read()
    time.sleep(sample_s)
    used: dict = {}
    for pid, (name, val) in read().items():
        if pid in before and val > before[pid][1]:
            used[name] = used.get(name, 0) + val - before[pid][1]
    return sorted(used, key=used.get, reverse=True)[:top]


def wait_rows(load5: float, cores: int, root: str = "/", who=busiest) -> list[dict]:
    """Processor and disk, judged by the time programs really waited for them;
    [] without PSI. A long queue of low-priority work is not a slow machine."""
    p = psi(root)
    if "cpu" not in p:
        return []
    cpu, io = p["cpu"]["some"], p.get("io", {})
    def names(key):  # noqa: E306
        got = who(root, key)
        return f"; busiest: {', '.join(got)}" if got else ""
    st = "fail" if cpu >= 80 else "warn" if cpu >= 40 else "pass"
    rows = [{"name": "CPU Pressure", "status": st,
             "detail": f"something waited for a core {cpu:.0f}% of the last minute (load {load5:.1f} on {cores} cores)"
                       + (names("cpu") if st != "pass" else ""),
             "fix_hint": "Too much runs at once: `aegis ps --sort cpu` shows what", "value": cpu}]
    if io:
        full, some = io["full"], io["some"]
        st = "fail" if full >= 40 else "warn" if full >= 15 or some >= 40 else "pass"
        rows.append({"name": "Disk Pressure", "status": st,
                     "detail": f"everything waited for the disk {full:.0f}% of the last minute"
                               + (names("io") if st != "pass" else ""),
                     "fix_hint": "One heavy copy, backup or scan at a time", "value": full})
    return rows


def swap_info(root: str = "/") -> dict:
    """{"zram_gb": swapped data on zram, "zram_ram_gb": RAM it really takes,
    "disk_gb": swapped data on a disk}."""
    zram = disk = ram = 0.0
    for line in _read(root, "/proc/swaps").splitlines()[1:]:
        f = line.split()
        if len(f) < 4 or not f[3].isdigit():
            continue
        dev = os.path.basename(f[0])
        if dev.startswith("zram"):
            zram += int(f[3]) * 1024
            mm = _read(root, f"/sys/block/{dev}/mm_stat").split()
            ram += int(mm[2]) if len(mm) > 2 and mm[2].isdigit() else 0
        else:
            disk += int(f[3]) * 1024
    return {"zram_gb": round(zram / GB, 2), "zram_ram_gb": round(ram / GB, 2), "disk_gb": round(disk / GB, 2)}


def memory_stalled(pressure: dict, cfg: dict | None = None):
    """True / False from PSI, None when the kernel does not say."""
    m = (pressure or {}).get("memory")
    if not m:
        return None
    cfg = cfg or {}
    return (m["full"] >= _num(cfg, "psi_mem_full", DEFAULTS["psi_mem_full"])
            or m["some"] >= _num(cfg, "psi_mem_some", DEFAULTS["psi_mem_some"]))


def swap_is_a_problem(used_gb: float, used_pct: float, limit_gb: float, pressure: dict, sw: dict,
                      cfg: dict | None = None) -> bool:
    """Is this swap usage worth an alert?

    With PSI: over the limit AND tasks stall on memory, or swap almost
    exhausted (the next step is the OOM killer). Without PSI: over the limit,
    a zram page counted for the RAM it takes, not for the data it holds."""
    if used_gb > limit_gb and used_pct >= 95:
        return True
    stalled = memory_stalled(pressure, cfg)
    if stalled is None:
        return sw.get("disk_gb", 0.0) + sw.get("zram_ram_gb", 0.0) > limit_gb if sw.get("zram_gb") \
            else used_gb > limit_gb
    return used_gb > limit_gb and stalled


def swap_row(used: int, total: int, root: str = "/") -> dict | None:
    """The `Swap Usage` health row, qualified by PSI; None without PSI."""
    pressure = psi(root)
    stalled = memory_stalled(pressure)
    if stalled is None:
        return None
    pct = 100.0 * used / total if total else 0.0
    sw = swap_info(root)
    st = "fail" if stalled and pct > 80 else "warn" if (stalled and pct > 50) or pct >= 95 else "pass"
    where = f", zram: {sw['zram_ram_gb'] * GB / 1024 ** 3:.1f} GB of RAM" if sw["zram_gb"] else ""
    return {"name": "Swap Usage", "status": st,
            "detail": f"{pct:.1f}% ({used / 1024 ** 3:.1f} GB{where}), " + ("tasks stall on memory" if stalled else "idle"),
            "fix_hint": "Close the heaviest apps (`aegis ps --sort ram`)", "value": pct}
