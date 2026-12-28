"""Disk analyzer and large file finder for macmon."""

import heapq
import json
import os
import queue
import stat
import threading
import time
from pathlib import Path

import typer
from rich.markup import escape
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


def _other_volumes(base: Path) -> list[dict]:
    """Fixed volumes mounted below ``base`` (Linux): a walk stops at their door,
    so ``/`` alone would miss /home or /data when they have a disk of their own."""
    if not IS_LINUX:
        return []
    try:
        from . import linux_vitals
        return [v for v in linux_vitals.volumes()
                if not v["tmpfs"] and not v["removable"] and Path(v["mp"]) != base and Path(v["mp"]).is_relative_to(base)]
    except Exception:
        return []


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


def _scan_big_files(base: Path, min_bytes: int, file_type: str = None, older: int = None, budget_s: float = 60.0,
                    partial: list | None = None) -> list[dict]:
    """The largest files under ``base`` (top 50, biggest first) as dicts --
    the walk behind ``aegis bigfiles`` and the app's Disk view. It stops after
    ``budget_s`` seconds; ``partial`` then receives the base it did not finish."""
    now = time.time()
    max_results = 200

    skip_dirs = {".git", "node_modules", ".venv", "venv", "__pycache__", ".Trash", "Library"}
    skip_abs = SKIP_MOUNTS      # shared with _disk_entries so the two walkers cannot drift

    # Bounded min-heap of (size, seq, entry) holding the N largest files
    heap = []
    seq = 0

    def keep(folder: str, name: str) -> bool:
        return name not in skip_dirs and not name.startswith(".Spotlight") and os.path.join(folder, name) not in skip_abs

    def visit(path: str, st):          # called under the walk's lock
        nonlocal seq
        size = disk_bytes(st)          # what removing it would give back
        if size < min_bytes:
            return
        fpath = Path(path)
        if file_type and fpath.suffix.lower().lstrip(".") != file_type.lower().lstrip("."):
            return
        # Spotlight refreshes atime, so a file only counts as old if BOTH atime and mtime are old
        if older and (now - max(st.st_atime, st.st_mtime)) / 86400 < older:
            return
        emoji, category = _categorize_file(fpath)
        item = (size, seq, {"path": path, "size": size, "atime": st.st_atime, "mtime": st.st_mtime,
                            "emoji": emoji, "category": category})
        seq += 1
        if len(heap) < max_results:
            heapq.heappush(heap, item)
        else:
            heapq.heappushpop(heap, item)

    tops = [base] + [Path(v["mp"]) for v in _other_volumes(base)]
    done = _measure(tops, set(), None, {str(t): _walk_dev(t) for t in tops}, budget_s, keep=keep, visit=visit, floor=min_bytes)
    if partial is not None:
        partial.extend(t for t, r in done.items() if not r[2])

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
        cut: list = []
        big_files = _scan_big_files(base, min_bytes, file_type, older, partial=cut)
        progress.remove_task(task)

    if json_out:
        console.print_json(json.dumps(big_files, default=str))
        return

    if not big_files:
        console.print(f"[yellow]Nothing over {format_size(min_bytes)} seen in one minute, the scan is not complete: "
                      "give a smaller folder.[/]" if cut else
                      f"[green]No files larger than {format_size(min_bytes)} found![/]")
        return

    table = Table(title=f"Large Files (top {len(big_files)})", border_style="cyan")
    table.add_column("Size", justify="right", no_wrap=True)
    table.add_column("Path", overflow="fold", ratio=1)      # whole: a cut path cannot be opened
    table.add_column("Category", no_wrap=True)
    table.add_column("Modified", no_wrap=True)

    total = 0
    for f in big_files:
        mtime = format_date(f["mtime"])
        display_path = f["path"]
        home_str = str(Path.home())
        if display_path.startswith(home_str):
            display_path = "~" + display_path[len(home_str):]
        table.add_row(format_size(f["size"]), escape(display_path), f["category"], mtime)
        total += f["size"]

    table.add_row(f"[bold]{format_size(total)}[/]", "[bold]TOTAL[/]", "", "")
    console.print(table)
    if cut:
        console.print("[dim]Stopped after a minute, larger files may be missing: give a smaller folder.[/]")


def _measure(tops: list[Path], skip_paths: set[str], seen_links: set | None, dev, budget_s: float,
             keep=None, visit=None, floor: int = 0) -> dict:
    """{top: [size, files, complete]}: every folder of ``tops`` walked by a pool
    of threads sharing one queue, so one huge folder does not leave the others
    waiting. After ``budget_s`` seconds the walk stops and what is not finished
    is marked incomplete: a figure that is a minimum, never a wait without end.
    ``complete`` is None for a folder this user may not open.

    ``keep(folder, name)`` chooses the sub-folders, ``visit(path, st)`` sees the
    files of at least ``floor`` apparent bytes, one at a time. ``seen_links``
    None counts every name of a hardlinked file. ``dev`` is the volume to stay
    on, or {top: volume}."""
    out = {str(t): [0, 0, True] for t in tops}
    # looking for big files: near folders first, they sit there far more often than
    # deep inside a source tree, so a scan cut short has already seen the likely places
    todo: queue.Queue = queue.LifoQueue() if visit is None else queue.Queue()
    lock, end = threading.Lock(), time.monotonic() + budget_s
    for t in tops:
        todo.put((str(t), str(t)))

    def one(top: str, folder: str):
        size = count = 0
        subs, names = [], []
        with os.scandir(folder) as it:
            for e in it:
                (subs if e.is_dir(follow_symlinks=False) else names).append(e)
        dirs = _same_volume(folder, [e.name for e in subs if e.path not in skip_paths
                                      and (keep is None or keep(folder, e.name))],
                             dev.get(top) if isinstance(dev, dict) else dev)
        prune_dataless(folder, dirs)
        prune_junctions(folder, dirs)
        for d in dirs:
            todo.put((top, os.path.join(folder, d)))
        for e in names:
            try:
                st = os.lstat(e.path)      # DirEntry.stat has no inode nor link count on Windows
            except OSError:
                continue
            if not stat.S_ISREG(st.st_mode):
                continue
            if visit is not None and st.st_size >= floor:
                with lock:
                    visit(e.path, st)
            if st.st_nlink > 1 and seen_links is not None:
                with lock:
                    if (st.st_dev, st.st_ino) in seen_links:
                        continue
                    seen_links.add((st.st_dev, st.st_ino))
            size += disk_bytes(st)
            count += 1
        with lock:
            out[top][0] += size
            out[top][1] += count

    def work():
        while True:
            item = todo.get()
            try:
                if item is None:
                    return
                if time.monotonic() > end:
                    out[item[0]][2] = False
                else:
                    one(*item)
            except PermissionError:
                if item[0] == item[1]:
                    out[item[0]][2] = None      # closed from the top: unknown, not empty
            except OSError:
                pass
            finally:
                todo.task_done()

    from .autotune import workers
    pool = [threading.Thread(target=work, daemon=True, name="aegis-disk") for _ in range(workers())]
    for t in pool:
        t.start()
    todo.join()
    for _ in pool:
        todo.put(None)
    return out


def _disk_entries(base: Path, budget_s: float = 60.0) -> list[dict]:
    """Top-level entries of ``base`` with their sizes, biggest first (the
    figures behind ``aegis disk`` and the app's Disk view). ``partial`` marks a
    folder not walked to the end within ``budget_s``. Raises OSError /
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
    folders = []
    for d in sorted(base.iterdir()):
        if d.is_symlink() or is_junction(d) or str(d) in skip_paths:
            continue
        try:
            if d.is_dir():
                if not _same_volume(str(base), [d.name], dev):
                    continue                # another volume: `aegis disk <that path>` measures it
                folders.append((d, d.stat().st_mtime))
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

    measured = _measure([d for d, _ in folders], skip_paths, seen_links, dev, budget_s)
    for d, mtime in folders:
        size, count, complete = measured[str(d)]
        entries.append({"path": str(d), "name": d.name, "size": size, "count": count, "mtime": mtime,
                        **({} if complete else {"denied": True} if complete is None else {"partial": True})})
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
            f"[{size_color}]{'> ' if e.get('partial') else ''}{'no access' if e.get('denied') else format_size(e['size'])}[/]",
            f"{pct:.1f}%",
            str(e["count"]),
            mtime,
        )

    table.add_row("[bold]TOTAL[/]", f"[bold]{format_size(total)}[/]", "100%", "", "")
    console.print(table)
    for v in _other_volumes(base):
        console.print(f"[dim]Not counted here, a volume of its own: {v['label']}, "
                      f"{format_size(v['total'] - v['free'])} used -- `aegis disk {v['mp']}`[/]")
    if any(e.get("partial") for e in entries):
        console.print("[dim]'>' = at least: the folder was too big to measure in a minute. "
                      "`aegis disk <that folder>` goes further.[/]")
        return      # a minimum is not a point of the growth history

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
