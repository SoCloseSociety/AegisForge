"""Disk analyzer and large file finder for macmon."""

import heapq
import json
import os
import stat
import time
from pathlib import Path

import typer
from rich.panel import Panel
from rich.progress import Progress, SpinnerColumn, TextColumn
from rich.table import Table

from .platform_compat import IS_LINUX, is_junction, prune_junctions
from .utils import (
    console,
    dir_size,
    disk_bytes,
    format_date,
    format_size,
    get_db,
    prune_dataless,
)

# Mount points a full-disk walk (`disk`, `bigfiles`, the app's Disk view) must
# never descend into: /proc/kcore is a ~128 TB sparse file, /Volumes holds
# network / Time Machine mounts, and the data volume would be double-walked
# through the /System/Volumes/Data firmlink. Shared by _scan_big_files and
# _disk_entries so the two walkers cannot drift.
SKIP_MOUNTS = {"/proc", "/dev", "/sys", "/Volumes", "/System/Volumes",
               "/System/Volumes/Data", "/private/var/vm"}


def _same_volume(root: str, dirs: list[str], dev: int | None) -> list[str]:
    """Linux: the sub-directories that live on ``dev``, the device the walk
    started on (like `du -x`). Without this `aegis disk /` also walked every
    other disk, both sides of a bind mount and the network shares."""
    if dev is None:
        return dirs
    keep = []
    for d in dirs:
        try:
            if os.lstat(os.path.join(root, d)).st_dev == dev:
                keep.append(d)
        except OSError:
            continue
    return keep


def _walk_dev(base) -> int | None:
    try:
        return os.stat(base).st_dev if IS_LINUX else None
    except OSError:
        return None


FILE_CATEGORIES = {
    "disk_image": {
        "emoji": "\U0001f4c0",
        "extensions": {".dmg", ".iso", ".img", ".sparseimage", ".sparsebundle"},
    },
    "video": {
        "emoji": "\U0001f3ac",
        "extensions": {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".wmv", ".flv"},
    },
    "archive": {
        "emoji": "\U0001f4e6",
        "extensions": {".zip", ".tar.gz", ".rar", ".7z", ".tar.xz", ".tar.bz2", ".gz", ".bz2", ".xz", ".tgz"},
    },
    "vm_image": {
        "emoji": "\U0001f4be",
        "extensions": {".vmdk", ".vdi", ".qcow2", ".vhd", ".vhdx"},
    },
    "document": {
        "emoji": "\U0001f4c4",
        "extensions": {".pdf", ".psd", ".ai", ".indd", ".sketch"},
    },
}

MOBILE_BACKUP = Path.home() / "Library/Application Support/MobileSync"


def _categorize_file(path: Path) -> tuple[str, str]:
    suffix = path.suffix.lower()
    # Check compound extensions like .tar.gz
    name_lower = path.name.lower()
    if name_lower.endswith(".tar.gz") or name_lower.endswith(".tar.xz") or name_lower.endswith(".tar.bz2"):
        return "\U0001f4e6", "archive"

    for cat_name, info in FILE_CATEGORIES.items():
        if suffix in info["extensions"]:
            return info["emoji"], cat_name

    # Check if in Downloads and old
    if "Downloads" in str(path):
        return "\U0001f5c2\ufe0f", "download"

    return "\U0001f4c4", "other"


def _parse_size(size_str: str) -> int:
    s = size_str.strip().upper()
    multipliers = {
        "B": 1, "KB": 1024, "MB": 1024**2, "GB": 1024**3, "TB": 1024**4,
        "K": 1024, "M": 1024**2, "G": 1024**3, "T": 1024**4,
    }
    for unit, mult in sorted(multipliers.items(), key=lambda x: -len(x[0])):
        if s.endswith(unit):
            num = s[: -len(unit)].strip()
            if not num:
                break
            try:
                return int(float(num) * mult)
            except ValueError:
                break
    try:
        return int(s)
    except ValueError:
        console.print(f"[red]Invalid size: {size_str!r} -- use forms like 500M, 1.5GB, 100KB[/]")
        raise typer.Exit(code=1)


def _scan_big_files(base: Path, min_bytes: int, file_type: str = None, older: int = None) -> list[dict]:
    """The largest files under ``base`` (top 50, biggest first) as dicts --
    the walk behind ``aegis bigfiles`` and the app's Disk view."""
    now = time.time()
    max_results = 200

    skip_dirs = {".git", "node_modules", ".venv", "venv", "__pycache__", ".Trash", "Library"}
    skip_abs = SKIP_MOUNTS      # shared with _disk_entries so the two walkers cannot drift

    # Bounded min-heap of (size, seq, entry) holding the N largest files
    heap = []
    seq = 0
    dev = _walk_dev(base)

    for root, dirs, files in os.walk(base):
        # Skip system directories (by name) and the dangerous mount points (by path)
        dirs[:] = [d for d in dirs if d not in skip_dirs and not d.startswith(".Spotlight")
                   and os.path.join(root, d) not in skip_abs]
        dirs[:] = _same_volume(root, dirs, dev)
        prune_dataless(root, dirs)
        prune_junctions(root, dirs)
        for fname in files:
            fpath = Path(root) / fname
            if fpath.is_symlink():
                continue
            try:
                st = fpath.stat()
                size = disk_bytes(st)   # what removing it would give back
                if size < min_bytes:
                    continue

                # Filter by type
                if file_type and not fpath.suffix.lower().lstrip(".") == file_type.lower().lstrip("."):
                    continue

                # Filter by age -- Spotlight refreshes atime, so a file
                # only counts as old if BOTH atime and mtime are old
                if older:
                    last_use = max(st.st_atime, st.st_mtime)
                    if (now - last_use) / 86400 < older:
                        continue

                emoji, category = _categorize_file(fpath)
                item = (size, seq, {
                    "path": str(fpath),
                    "size": size,
                    "atime": st.st_atime,
                    "mtime": st.st_mtime,
                    "emoji": emoji,
                    "category": category,
                })
                seq += 1
                if len(heap) < max_results:
                    heapq.heappush(heap, item)
                else:
                    heapq.heappushpop(heap, item)
            except (OSError, PermissionError):
                continue

    big_files = [item[2] for item in heap]

    # iOS/macOS backups -- include when the scanned base contains the home dir
    if MOBILE_BACKUP.exists() and (Path.home() == base or Path.home().is_relative_to(base)):
        try:
            s = dir_size(MOBILE_BACKUP)
            if s >= min_bytes:
                big_files.append({
                    "path": str(MOBILE_BACKUP),
                    "size": s,
                    "atime": MOBILE_BACKUP.stat().st_atime,
                    "mtime": MOBILE_BACKUP.stat().st_mtime,
                    "emoji": "\U0001f4f1",
                    "category": "iOS backup",
                })
        except (OSError, PermissionError):
            pass

    big_files.sort(key=lambda x: x["size"], reverse=True)
    return big_files[:50]


def find_big_files(
    path: str = "~",
    min_size: str = "50MB",
    file_type: str = None,
    older: int = None,
    json_out: bool = False,
):
    base = Path(path).expanduser()
    min_bytes = _parse_size(min_size)

    if not json_out:
        console.print(Panel(f"[bold]aegis bigfiles[/] -- {base} (min: {format_size(min_bytes)})", border_style="cyan"))

    with Progress(SpinnerColumn(), TextColumn("{task.description}"), console=console) as progress:
        task = progress.add_task("Scanning for large files...", total=None)
        big_files = _scan_big_files(base, min_bytes, file_type, older)
        progress.remove_task(task)

    if json_out:
        console.print_json(json.dumps(big_files, default=str))
        return

    if not big_files:
        console.print(f"[green]No files larger than {format_size(min_bytes)} found![/]")
        return

    table = Table(title=f"Large Files (top {len(big_files)})", border_style="cyan")
    table.add_column("", width=2)
    table.add_column("Path", width=50)
    table.add_column("Size", justify="right", width=12)
    table.add_column("Category", width=12)
    table.add_column("Last Access", width=14)
    table.add_column("Modified", width=14)

    total = 0
    for f in big_files:
        atime = format_date(f["atime"])
        mtime = format_date(f["mtime"])
        # Truncate path for display
        display_path = f["path"]
        home_str = str(Path.home())
        if display_path.startswith(home_str):
            display_path = "~" + display_path[len(home_str):]
        if len(display_path) > 50:
            display_path = "..." + display_path[-47:]

        table.add_row(f["emoji"], display_path, format_size(f["size"]), f["category"], atime, mtime)
        total += f["size"]

    table.add_row("", "[bold]TOTAL[/]", f"[bold]{format_size(total)}[/]", "", "", "")
    console.print(table)


def _size_and_count(path: Path, skip_paths: set[str], seen_links: set = None,
                    dev: int | None = None) -> tuple[int, int]:
    """Size on disk and file count in one traversal (prunes skip_paths). Each
    hardlinked file counts once per ``seen_links``: share the set between
    folders and their sum is what the disk really holds."""
    total = 0
    count = 0
    seen_links = set() if seen_links is None else seen_links
    try:
        for root, dirs, files in os.walk(path):
            dirs[:] = _same_volume(root, [d for d in dirs if os.path.join(root, d) not in skip_paths], dev)
            prune_dataless(root, dirs)
            prune_junctions(root, dirs)
            for fname in files:
                try:
                    st = os.lstat(os.path.join(root, fname))
                except OSError:
                    continue
                if not stat.S_ISREG(st.st_mode):
                    continue
                if st.st_nlink > 1:
                    key = (st.st_dev, st.st_ino)
                    if key in seen_links:
                        continue
                    seen_links.add(key)
                total += disk_bytes(st)
                count += 1
    except (OSError, PermissionError):
        pass
    return total, count


def _disk_entries(base: Path) -> list[dict]:
    """Top-level entries of ``base`` with their sizes, biggest first (the
    figures behind ``aegis disk`` and the app's Disk view). Raises OSError /
    PermissionError when ``base`` itself cannot be listed."""
    home = Path.home()
    # Never descend into these mount points wherever they appear -- not only at
    # "/": disk("/System") would otherwise double-walk the data volume through the
    # /System/Volumes/Data firmlink, and disk("/private") would sum the swapfiles.
    # Same set as _scan_big_files (SKIP_MOUNTS).
    skip_paths = set(SKIP_MOUNTS)
    if base == home:
        skip_paths.add(str(home / ".Trash"))
        skip_paths.add(str(home / "Library/CloudStorage"))

    entries = []
    seen_links: set[tuple[int, int]] = set()
    dev = _walk_dev(base)
    for d in sorted(base.iterdir()):
        if d.is_symlink() or is_junction(d) or str(d) in skip_paths:
            continue
        try:
            if d.is_dir():
                if not _same_volume(str(base), [d.name], dev):
                    continue                # another volume: `aegis disk <that path>` measures it
                s, count = _size_and_count(d, skip_paths, seen_links, dev)
                mtime = d.stat().st_mtime
                entries.append({
                    "path": str(d),
                    "name": d.name,
                    "size": s,
                    "count": count,
                    "mtime": mtime,
                })
            elif d.is_file():
                st = d.stat()
                size = disk_bytes(st)
                if st.st_nlink > 1:
                    if (st.st_dev, st.st_ino) in seen_links:
                        size = 0
                    seen_links.add((st.st_dev, st.st_ino))
                entries.append({
                    "path": str(d),
                    "name": d.name,
                    "size": size,
                    "count": 1,
                    "mtime": st.st_mtime,
                })
        except (OSError, PermissionError):
            continue

    entries.sort(key=lambda x: x["size"], reverse=True)
    return entries


def analyze_disk(path: str = "~", json_out: bool = False):
    base = Path(path).expanduser()
    if not json_out:
        console.print(Panel(f"[bold]aegis disk[/] -- {base}", border_style="cyan"))

    try:
        entries = _disk_entries(base)
    except (OSError, PermissionError):
        console.print(f"[red]Cannot read {base}[/]")
        return
    total = sum(e["size"] for e in entries)

    if json_out:
        console.print_json(json.dumps(entries[:15], default=str))
        return

    table = Table(title=f"Disk Usage: {base}", border_style="cyan")
    table.add_column("Directory", width=30)
    table.add_column("Size", justify="right", width=12)
    table.add_column("%", justify="right", width=6)
    table.add_column("Files", justify="right", width=8)
    table.add_column("Modified", width=14)

    for e in entries[:15]:
        pct = (e["size"] / total * 100) if total > 0 else 0
        mtime = format_date(e["mtime"])
        size_color = "red" if e["size"] > 1024**3 else "yellow" if e["size"] > 500 * 1024**2 else "white"
        table.add_row(
            e["name"][:30],
            f"[{size_color}]{format_size(e['size'])}[/]",
            f"{pct:.1f}%",
            str(e["count"]),
            mtime,
        )

    table.add_row("[bold]TOTAL[/]", f"[bold]{format_size(total)}[/]", "100%", "", "")
    console.print(table)

    # Track in DB for growth detection
    try:
        db = get_db()
        db.execute(
            "INSERT INTO scan_history (scan_type, total_size, details) VALUES (?, ?, ?)",
            ("disk", total, str(base)),
        )
        db.commit()
        db.close()
    except Exception:
        pass
