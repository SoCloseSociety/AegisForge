"""Dev garbage collector for macmon."""

import json
import os
import queue
import re
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from rich.panel import Panel
from rich.progress import Progress, SpinnerColumn, TextColumn
from rich.table import Table

from .cleaner import trash_note
from .config import load_config
from .platform_compat import IS_LINUX, prune_junctions, trash_refusal
from .utils import (
    MACMON_DIR,
    confirm_action,
    console,
    dir_size,
    disk_bytes,
    format_size,
    get_db,
    log_action,
    prune_dataless,
    removal_blocker,
    run_cmd,
)

try:
    from send2trash import send2trash
except ImportError:
    send2trash = None


def _pip_cache_dirs() -> list[Path]:
    """pip's cache location differs per OS (was hardcoded to the macOS path)."""
    from .platform_compat import IS_MAC, IS_WINDOWS
    home = Path.home()
    if IS_MAC:
        return [home / "Library/Caches/pip"]
    if IS_WINDOWS:
        local = os.environ.get("LOCALAPPDATA")
        return [Path(local) / "pip/Cache"] if local else [home / "AppData/Local/pip/Cache"]
    return [Path(os.environ.get("XDG_CACHE_HOME", home / ".cache")) / "pip"]


def _trash_or_rm(path: Path, permanent: bool = False) -> bool:
    blocker = removal_blocker(path)
    if blocker:
        console.print(f"[yellow]Skipped (refused, {blocker}): {path}[/]")
        return False
    if permanent:
        try:
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path, ignore_errors=True)
            else:
                path.unlink(missing_ok=True)
        except OSError:
            return False
        return not os.path.lexists(path)
    why = trash_refusal(path)
    if why:   # Windows would delete it for good and call it a success
        console.print(f"[yellow]Skipped ({why}): {path}[/]")
        return False
    if send2trash:
        try:
            send2trash(str(path))
            return not os.path.lexists(path)
        except Exception:
            pass
    console.print(f"[yellow]Skipped (Trash unavailable): {path}[/]")
    return False


def _delete_paths(paths: list[str], permanent: bool, stale_cutoff: float = None) -> int:
    """Delete paths, returning the number of bytes actually freed. With
    ``stale_cutoff`` the project around each path is judged again first: work
    may have resumed while the prompt was waiting."""
    freed = 0
    if IS_LINUX:         # a tool may be running from its own cache (npx does)
        from . import linux_cleaner
        idle = set(linux_cleaner.still_idle(paths))
        for path_str in paths:
            if path_str not in idle and os.path.lexists(path_str):
                console.print(f"[yellow]Skipped (in use): {path_str}[/]")
        paths = [x for x in paths if x in idle]
    for path_str in paths:
        p = Path(path_str)
        if stale_cutoff is not None and _project_active(p.parent, stale_cutoff):
            console.print(f"[yellow]Skipped (project active again): {p}[/]")
            continue
        if not p.exists():
            continue
        try:
            size = dir_size(p) if p.is_dir() else disk_bytes(p.lstat())
        except OSError:
            size = 0
        if (p / "pyvenv.cfg").is_file():
            _keep_package_list(p)
        if _trash_or_rm(p, permanent) and not p.exists():
            freed += size
    return freed


def _keep_package_list(venv: Path):
    """Write down what a virtual environment held, to be able to build it again."""
    names = sorted(m.group(1).replace("-", "==", 1) for pat in ("lib/python*/site-packages", "Lib/site-packages")
                   for sp in venv.glob(pat) for d in sp.glob("*.dist-info")
                   if (m := re.match(r"(.+-[^-]+)\.dist-info$", d.name)))
    if not names:
        return
    try:
        folder = MACMON_DIR / "venvs"
        folder.mkdir(parents=True, exist_ok=True)
        slug = re.sub(r"[^\w.-]+", "_", str(venv.parent).strip("/\\"))[-120:]
        dest = folder / f"{slug}.txt"
        dest.write_text(f"# {venv}\n" + "\n".join(names) + "\n", encoding="utf-8")
        console.print(f"[dim]  Its {len(names)} packages are listed in {dest}[/]")
    except OSError:
        pass


def package_caches() -> list[dict]:
    """What package managers download again on demand."""
    home, out = Path.home(), []
    pips = [p for p in _pip_cache_dirs() if p.exists()][:1]
    for name, path in [("npm cache (~/.npm)", home / ".npm"), ("pnpm store", home / ".pnpm-store"),
                       ("yarn cache", home / ".yarn/cache"), ("bun cache", home / ".bun/install/cache"),
                       *(("pip cache", p) for p in pips), ("Cargo registry", home / ".cargo/registry")]:
        size = dir_size(path) if path.exists() else 0
        if size > 0:
            out.append({"name": name, "size": size, "count": 1, "paths": [str(path)], "action": "delete"})
    return out


def collect(say=lambda msg: None) -> dict:
    """The whole scan, nothing touched: {"categories": what may go, "stores":
    what is only shown, "complete": False when the projects were not all visited}."""
    cfg = load_config().get("gc", {})
    say("Scanning package caches, projects, Docker and tool stores...")
    with ThreadPoolExecutor(max_workers=4) as pool:       # each waits on something different
        packages, docker, stores = pool.submit(package_caches), pool.submit(_check_docker), pool.submit(_find_stores)
        tree = _walk_projects(_project_bases(cfg.get("project_dirs") or ()))
        found = [_find_stale_node_modules(cfg.get("node_modules_stale_days", 14), tree),
                 _find_stale_venvs(cfg.get("venv_stale_days", 14), tree), _find_pycache(cfg.get("node_modules_stale_days", 14), tree),
                 _find_ds_store()]
        say("Checking Homebrew, simulators and Go...")
        derived = Path.home() / "Library/Developer/Xcode/DerivedData"
        found.append(_category("Xcode DerivedData", [derived] if derived.exists() else []))
        categories = packages.result() + [c for c in found if c["size"] > 0]
        categories += [c for c in (_check_homebrew(), _check_simulators(), _check_go_cache()) if c]
        return {"categories": categories + docker.result(), "stores": stores.result(), "complete": tree["complete"]}


def run_gc(
    scan: bool = False,
    clean: bool = False,
    all_gc: bool = False,
    force_yes: bool = False,
    permanent: bool = False,
    json_out: bool = False,
):
    if json_out:
        found = collect()
        console.print_json(json.dumps(found["categories"] + found["stores"], default=str))
        return
    console.print(Panel("[bold]aegis gc[/] -- Dev Garbage Collector", border_style="yellow"))
    with Progress(SpinnerColumn(), TextColumn("{task.description}"), console=console) as progress:
        task = progress.add_task("Scanning dev garbage...", total=None)
        found = collect(lambda m: progress.update(task, description=m))
        progress.remove_task(task)
    stores = found["stores"]
    # what does not come back by itself is never part of the total nor of --all
    by_hand = [c for c in found["categories"] if c.get("optional")]
    categories = [c for c in found["categories"] if not c.get("optional")]

    # Display
    total_size = sum(c["size"] for c in categories)
    total_count = sum(c["count"] for c in categories)

    table = Table(title="Dev Garbage Summary", border_style="yellow")
    table.add_column("Category", style="cyan", overflow="fold")
    table.add_column("Items", justify="right", width=8)
    table.add_column("Size", justify="right", width=12)

    for c in sorted(categories, key=lambda x: x["size"], reverse=True):
        table.add_row(c["name"], str(c["count"]), format_size(c["size"]))

    table.add_row("[bold]TOTAL[/]", f"[bold]{total_count}[/]", f"[bold]{format_size(total_size)}[/]")
    console.print(table)

    if not found["complete"]:
        console.print("[yellow]The projects were not all visited in time: there may be more.[/]")
    if by_hand:
        t = Table(title="Not rebuilt by themselves: `aegis gc --clean` asks for each, --all leaves them", border_style="yellow")
        t.add_column("Category", overflow="fold")
        t.add_column("Items", justify="right")
        t.add_column("Size", justify="right")
        for c in by_hand:
            t.add_row(c["name"], str(c["count"]), format_size(c["size"]))
        console.print(t)
    if stores:
        kept = Table(title="Kept: big stores of your tools (never removed here)", border_style="dim")
        for col, kw in (("Store", {"overflow": "fold"}), ("Size", {"justify": "right"}),
                        ("To make room", {"overflow": "fold"})):
            kept.add_column(col, **kw)
        for c in sorted(stores, key=lambda x: x["size"], reverse=True):
            kept.add_row(c["name"], format_size(c["size"]), c["hint"])
        console.print(kept)

    asked = clean and by_hand
    if scan or (total_size == 0 and not asked):
        if total_size == 0:
            console.print("[green]No dev garbage found![/]")
        else:
            console.print("\n[dim]Preview only. Use --clean or --all to clean.[/]")
        return

    if all_gc:
        if confirm_action(f"Clean {format_size(total_size)} of dev garbage?", force_yes=force_yes):
            _execute_gc(categories, permanent, force_yes)
    elif clean:
        _interactive_gc(categories + by_hand, permanent)


def _execute_gc(categories: list[dict], permanent: bool = False, force_yes: bool = False):
    total_freed = 0
    for c in categories:
        action = c.get("action", "delete")
        if action == "brew_cleanup":
            _, _, rc = run_cmd(["brew", "cleanup", "--prune=all"], timeout=120)
            if rc == 0:
                total_freed += c["size"]
                console.print("  [green]Homebrew cleanup done[/]")
        elif action == "docker_prune":
            ran = False
            for cmd in c.get("commands", []):
                if cmd[:3] == ["docker", "container", "prune"]:
                    # Container prune gets its own explicit confirmation
                    console.print(f"  [yellow]About to prune: {c['name']}[/]")
                    if not force_yes and not confirm_action("  Run `docker container prune -f`?"):
                        console.print("  [dim]Skipped Docker container prune[/]")
                        continue
                _, _, rc = run_cmd(cmd, timeout=120)
                if rc == 0:
                    ran = True
            if ran:
                total_freed += c["size"]
                console.print("  [green]Docker cleanup done[/]")
        elif action == "simctl":
            _, _, rc = run_cmd(["xcrun", "simctl", "delete", "unavailable"], timeout=60)
            if rc == 0:
                total_freed += c["size"]
        elif action == "go_clean":
            _, _, rc = run_cmd(["go", "clean", "-modcache"], timeout=300)
            if rc == 0:
                total_freed += c["size"]
                console.print("  [green]Go module cache cleaned[/]")
        else:
            freed = _delete_paths(c.get("paths", []), permanent, c.get("stale_cutoff"))
            total_freed += freed
            console.print(f"  [green]Cleaned {c['name']} ({format_size(freed)})[/]")

    console.print(f"\n[green bold]Total freed: ~{format_size(total_freed)}[/]" + trash_note(total_freed, permanent))
    log_action("gc", f"freed ~{format_size(total_freed)}")

    db = get_db()
    db.execute(
        "INSERT INTO scan_history (scan_type, total_size, freed_size) VALUES (?, ?, ?)",
        ("gc", sum(c["size"] for c in categories), total_freed),
    )
    db.commit()
    db.close()


def _interactive_gc(categories: list[dict], permanent: bool = False):
    total_freed = 0
    for c in sorted(categories, key=lambda x: x["size"], reverse=True):
        if c["size"] == 0:
            continue
        action = c.get("action", "delete")
        # only files go through the Trash: the tools delete at once
        final = " This is FINAL: it does not go to the Trash." if permanent or action != "delete" else ""
        if confirm_action(f"  Clean {c['name']} ({format_size(c['size'])})?{final}"):
            if action == "brew_cleanup":
                _, _, rc = run_cmd(["brew", "cleanup", "--prune=all"], timeout=120)
                if rc == 0:
                    total_freed += c["size"]
                    console.print(f"  [green]Cleaned {c['name']}[/]")
            elif action == "docker_prune":
                ran = False
                for cmd in c.get("commands", []):
                    _, _, rc = run_cmd(cmd, timeout=120)
                    if rc == 0:
                        ran = True
                if ran:
                    total_freed += c["size"]
                    console.print(f"  [green]Cleaned {c['name']}[/]")
            elif action == "simctl":
                _, _, rc = run_cmd(["xcrun", "simctl", "delete", "unavailable"], timeout=60)
                if rc == 0:
                    total_freed += c["size"]
                    console.print(f"  [green]Cleaned {c['name']}[/]")
            elif action == "go_clean":
                _, _, rc = run_cmd(["go", "clean", "-modcache"], timeout=300)
                if rc == 0:
                    total_freed += c["size"]
                    console.print(f"  [green]Cleaned {c['name']}[/]")
            else:
                freed = _delete_paths(c.get("paths", []), permanent, c.get("stale_cutoff"))
                total_freed += freed
                console.print(f"  [green]Cleaned {c['name']} ({format_size(freed)})[/]")

    console.print(f"\n[green bold]Total freed: ~{format_size(total_freed)}[/]" + trash_note(total_freed, permanent))
    log_action("gc_interactive", f"freed ~{format_size(total_freed)}")


# ── Scanners ─────────────────────────────────────────────────────────────

def _latest_mtime(candidates: list[Path]) -> float:
    """Max mtime over the candidates that exist (0.0 if none do)."""
    latest = 0.0
    for p in candidates:
        try:
            mt = p.stat().st_mtime
            if mt > latest:
                latest = mt
        except OSError:
            continue
    return latest


# Looking for one recent file stops there: an enormous tree is "active", not free.
_ACTIVITY_SCAN_LIMIT = 50_000


def _project_active(project: Path, cutoff: float, limit: int = None) -> bool:
    """True when anything in the project changed since ``cutoff``: a source
    file, or its git repository (a commit appends to logs/HEAD but leaves HEAD
    itself untouched). Editing src/ never changes the mtime of the project
    folder, so its own date and the lockfiles prove nothing. A date in the
    future counts as recent. When in doubt (tree too big, unreadable): active."""
    limit = _ACTIVITY_SCAN_LIMIT if limit is None else limit
    home = Path.home()
    for d in (project, *project.parents):
        if d == home:
            break
        if (d / ".git").exists():
            git = _git_dir(d)
            if _latest_mtime([git / "logs/HEAD", git / "HEAD"]) >= cutoff:
                return True
            break
    seen = 0
    try:
        for root, dirs, files in os.walk(project):
            dirs[:] = [d for d in dirs if d not in (".git", "node_modules", "__pycache__")
                       and not os.path.exists(os.path.join(root, d, "pyvenv.cfg"))]
            prune_dataless(root, dirs)
            for f in files:
                if f == ".DS_Store":      # rewritten by merely browsing the folder
                    continue
                seen += 1
                if seen > limit or os.lstat(os.path.join(root, f)).st_mtime >= cutoff:
                    return True
    except OSError:
        return True
    return False


def _unfinished(project: Path, known: dict) -> bool:
    """True when the repository around ``project`` holds changes nobody committed:
    the work is not over, however old. ``known`` keeps one answer per repository.
    No answer from git = unfinished."""
    root = _project_root(project / "x")
    if not (root / ".git").exists():
        return False
    if root not in known:
        # read only, and nothing the repository's own configuration could start
        out, _, rc = run_cmd(["git", "--no-optional-locks", "-c", "core.fsmonitor=false", "-C", str(root),
                              "status", "--porcelain", "--ignore-submodules=all"], timeout=15)
        known[root] = rc != 0 or bool(out.strip())
    return known[root]


def _git_dir(project: Path) -> Path:
    """Where the history of ``project`` is: its .git folder, or the one a
    worktree's or a submodule's .git FILE points to."""
    git = project / ".git"
    try:
        if git.is_file():
            text = git.read_text(encoding="utf-8", errors="replace").strip()
            if text.startswith("gitdir:"):
                return (project / text[7:].strip()).resolve()
    except OSError:
        pass
    return git


def _project_root(path: Path) -> Path:
    """The repository around ``path``, else the folder that holds it."""
    home = Path.home()
    for d in path.parents:
        if d == home:
            break
        if (d / ".git").exists():
            return d
    return path.parent


def _search_bases(*names: str) -> list[Path]:
    """The existing ~/<name> project folders, each real folder once: with
    ~/code -> ~/Documents/code the same project would be listed twice."""
    bases, real = [], []
    for name in names:
        base = Path.home() / name
        if not base.is_dir():
            continue
        r = os.path.realpath(base)
        if any(r == o or r.startswith(o + os.sep) for o in real):
            continue
        # A later base may contain an earlier one: keep the wider of the two.
        keep = [i for i, o in enumerate(real) if not o.startswith(r + os.sep)]
        bases, real = [bases[i] for i in keep] + [base], [real[i] for i in keep] + [r]
    return bases


def _data_volumes() -> list[str]:
    """The fixed disks of a Linux machine, the system one apart."""
    if not IS_LINUX:
        return []
    try:
        from . import linux_vitals
        return [v["mp"] for v in linux_vitals.volumes() if v["mp"] != "/" and not v["tmpfs"] and not v["removable"]]
    except Exception:
        return []


def _project_bases(extra=(), home: Path = None, volumes=None) -> list[Path]:
    """Where projects live: the usual folders, those named in the configuration
    (``gc.project_dirs``), and any visible folder of the home or of a data disk
    that holds a git repository at most two levels down."""
    home = home or Path.home()
    volumes = _data_volumes() if volumes is None else volumes
    names = [str(Path(os.path.expanduser(str(x)))) for x in extra]
    names += ["Projects", "Documents", "Desktop", "Developer", "dev", "code", "src", "work", "repos"]
    for parent in [home, *map(Path, volumes)]:
        try:
            kids = sorted(parent.iterdir())
        except OSError:
            continue
        for d in kids:
            if d.name.startswith(".") or d.name in _NOT_PROJECTS or d.is_symlink() or os.path.ismount(d):
                continue
            try:
                if parent != home and d.samefile(home.parent):     # /home itself, bind-mounted from that disk
                    continue
                if d.is_dir() and _holds_repo(d):
                    names.append(str(d))
            except OSError:
                continue
    return _search_bases(*names)


_NOT_PROJECTS = {"Library", "AppData", "Applications", "NAS", "lost+found", "snap"}


def _holds_repo(d: Path, depth: int = 2) -> bool:
    if (d / ".git").exists():
        return True
    if depth <= 0:
        return False
    try:
        with os.scandir(d) as it:
            subs = [Path(e.path) for e in it if e.is_dir(follow_symlinks=False) and not e.name.startswith(".")][:200]
    except OSError:
        return False
    return any(_holds_repo(x, depth - 1) for x in subs)


def _walk_projects(bases: list[Path], budget_s: float = 60.0) -> dict:
    """One walk for the three things a project leaves behind: {"node_modules",
    "venvs", "pycache": folders, "complete": False when the time ran out}.
    Never enters node_modules, a virtual environment or .git."""
    out = {"node_modules": [], "venvs": [], "pycache": [], "complete": True}
    end = time.monotonic() + budget_s
    todo: queue.Queue = queue.Queue()
    for base in bases:
        todo.put(str(base))

    def one(root: str):
        with os.scandir(root) as it:
            entries = list(it)
        names = {e.name for e in entries}
        if "pyvenv.cfg" in names and os.path.basename(root) not in _VENV_NAMES:
            return                                  # a virtual environment under another name: its own business
        dirs = [e.name for e in entries if e.name != ".git" and e.is_dir(follow_symlinks=False)]
        prune_junctions(root, dirs)
        prune_dataless(root, dirs)
        for name in dirs:
            d = Path(root) / name
            if name == "node_modules":
                if "package.json" in names:
                    out["node_modules"].append(d)
            elif name == "__pycache__":
                out["pycache"].append(d)
            elif name in _VENV_NAMES and os.path.exists(d / "pyvenv.cfg"):
                out["venvs"].append(d)
            else:
                todo.put(str(d))

    def work():
        while True:
            root = todo.get()
            try:
                if root is None:
                    return
                if time.monotonic() > end:
                    out["complete"] = False
                else:
                    one(root)
            except OSError:
                pass
            finally:
                todo.task_done()

    from .autotune import workers
    pool = [threading.Thread(target=work, daemon=True, name="aegis-projects") for _ in range(workers())]
    for t in pool:
        t.start()
    todo.join()
    for _ in pool:
        todo.put(None)
    for k in ("node_modules", "venvs", "pycache"):
        out[k].sort()
    return out


_VENV_NAMES = {".venv", "venv", "env", ".env"}


def _category(name: str, paths: list[Path], **more) -> dict:
    return {"name": name, "size": sum(map(dir_size, paths)), "count": len(paths), "paths": [str(p) for p in paths],
            "action": "delete", **more}


def _find_stale_node_modules(stale_days: int, tree: dict = None) -> dict:
    cutoff = time.time() - (stale_days * 86400)
    markers = ["package.json", "package-lock.json", "pnpm-lock.yaml", "yarn.lock", ".git/HEAD"]
    tree = tree or _walk_projects(_project_bases())
    # Stale only if ALL activity signals are older than cutoff
    dirty: dict = {}
    stale = [d for d in tree["node_modules"]
             if _latest_mtime([d.parent] + [d.parent / m for m in markers]) < cutoff
             and not _project_active(d.parent, cutoff) and not _unfinished(d.parent, dirty)]
    return _category(f"Stale node_modules (>{stale_days}d)", stale, stale_cutoff=cutoff)


def _find_stale_venvs(stale_days: int, tree: dict = None) -> dict:
    cutoff = time.time() - (stale_days * 86400)
    markers = [".git/HEAD", "pyproject.toml", "requirements.txt", "setup.py"]
    tree = tree or _walk_projects(_project_bases())
    dirty: dict = {}
    stale = [d for d in tree["venvs"]
             if 0 < _latest_mtime([d.parent / m for m in markers] + [d / "bin", d / "Scripts"]) < cutoff
             and not _project_active(d.parent, cutoff) and not _unfinished(d.parent, dirty)]
    return _category(f"Stale venvs (>{stale_days}d)", stale, stale_cutoff=cutoff, optional=True)


def _find_pycache(stale_days: int = 14, tree: dict = None) -> dict:
    """Those of the projects nobody works on: the others would be written again at once."""
    cutoff = time.time() - stale_days * 86400
    tree = tree or _walk_projects(_project_bases())
    by_root: dict[Path, list[Path]] = {}
    for d in tree["pycache"]:
        by_root.setdefault(_project_root(d), []).append(d)
    with ThreadPoolExecutor(max_workers=4) as pool:
        active = list(pool.map(lambda r: _project_active(r, cutoff), by_root))
    stale = [d for a, dirs in zip(active, by_root.values()) if not a for d in dirs]
    return _category(f"Stale __pycache__ (>{stale_days}d)", stale, stale_cutoff=cutoff)


# Big stores of the developer tools. Never removed from here: a build may be using
# them, or they hold models that take hours to download. Shown with the command
# of the tool that owns them.
_STORES = (
    ("Hugging Face models", (".cache/huggingface",), "hf cache delete"),
    ("Ollama models", (".ollama/models",), "ollama list, then ollama rm <model>"),
    ("Gradle caches", (".gradle/caches", ".gradle/wrapper"), "gradle --stop, then remove ~/.gradle/caches"),
    ("uv cache", (".cache/uv", "Library/Caches/uv", "AppData/Local/uv/cache"), "uv cache prune"),
    ("pnpm store", (".local/share/pnpm/store", "Library/pnpm/store", "AppData/Local/pnpm/store"), "pnpm store prune"),
    ("Playwright browsers", (".cache/ms-playwright", "Library/Caches/ms-playwright", "AppData/Local/ms-playwright"),
     "npx playwright uninstall --all"),
    ("Puppeteer browsers", (".cache/puppeteer",), "npx @puppeteer/browsers clear"),
    ("Android virtual devices", (".android/avd",), "avdmanager delete avd -n <name>"),
)
_STORE_MIN = 200e6


def _find_stores(home: Path = None) -> list[dict]:
    home, out = home or Path.home(), []
    for name, places, how in _STORES:
        found = [home / p for p in places if (home / p).is_dir() and not (home / p).is_symlink()]
        c = _category(name, found, action="info", hint=how) if found else None
        if c and c["size"] >= _STORE_MIN:
            out.append(c)
    return out


def _check_homebrew():
    out, _, rc = run_cmd(["brew", "--cache"], timeout=10)
    if rc != 0:
        return None
    if not out.strip():
        return None
    cache_path = Path(out.strip())
    if cache_path.exists():
        s = dir_size(cache_path)
        if s > 0:
            return {"name": "Homebrew cache", "size": s, "count": 1, "paths": [str(cache_path)], "action": "brew_cleanup"}
    return None


def _parse_docker_size(s: str) -> int:
    """Parse docker's decimal size notation (e.g. '1.2GB (48%)', '456.7MB', '0B')."""
    s = s.strip()
    if "(" in s:
        s = s.split("(", 1)[0].strip()
    s = s.upper()
    units = {"TB": 1000**4, "GB": 1000**3, "MB": 1000**2, "KB": 1000, "B": 1}
    for unit, mult in units.items():
        if s.endswith(unit):
            try:
                return int(float(s[: -len(unit)]) * mult)
            except ValueError:
                return 0
    return 0


def _check_docker() -> list[dict]:
    results = []
    _, _, rc = run_cmd(["docker", "info"], timeout=5)
    if rc != 0:
        return results

    # Reclaimable sizes per type from `docker system df`
    reclaimable = {}
    out, _, rc = run_cmd(
        ["docker", "system", "df", "--format", "{{.Type}}\t{{.Size}}\t{{.Reclaimable}}"],
        timeout=10,
    )
    if rc == 0:
        for line in out.strip().splitlines():
            parts = line.split("\t")
            if len(parts) >= 3:
                reclaimable[parts[0].strip()] = _parse_docker_size(parts[2])

    # Stopped containers: every state `container prune` removes, or the preview
    # would hide the never-started ("created") ones it deletes too.
    out, _, rc = run_cmd(["docker", "ps", "-a", "--filter", "status=exited", "--filter", "status=created",
                          "--filter", "status=dead", "--format", "{{.ID}}"], timeout=10)
    if rc == 0 and out.strip():
        count = len(out.strip().splitlines())
        if count > 0:
            results.append({
                "name": f"Docker stopped containers ({count})",
                "size": reclaimable.get("Containers", 0),
                "count": count,
                "paths": [],
                "action": "docker_prune",
                "optional": True,           # what was written inside them is lost
                "commands": [["docker", "container", "prune", "-f"]],
            })

    # Dangling images -- size the dangling set itself, NOT `system df`'s Images
    # reclaimable. That figure is what `image prune -a` would free (every unused
    # image, incl. tagged ones); this entry runs only the safe dangling prune,
    # so reporting the full number over-stated reclaimable space by 100x+.
    out, _, rc = run_cmd(
        ["docker", "images", "-f", "dangling=true", "--format", "{{.Size}}"],
        timeout=10,
    )
    if rc == 0 and out.strip():
        sizes = [s for s in out.strip().splitlines() if s.strip()]
        count = len(sizes)
        if count > 0:
            results.append({
                "name": f"Docker dangling images ({count})",
                "size": sum(_parse_docker_size(s) for s in sizes),
                "count": count,
                "paths": [],
                "action": "docker_prune",
                "optional": True,           # an image without a name may be the one to go back to
                "commands": [["docker", "image", "prune", "-f"]],
            })

    # Build cache -- only when docker reports non-zero reclaimable space
    build_cache = reclaimable.get("Build Cache", 0)
    if build_cache > 0:
        results.append({
            "name": "Docker build cache",
            "size": build_cache,
            "count": 1,
            "paths": [],
            "action": "docker_prune",
            "optional": True,               # a long build to do again
            "commands": [["docker", "builder", "prune", "-f"]],
        })

    return results


def _find_ds_store() -> dict:
    total_size = 0
    count = 0
    paths = []

    search_dirs = _search_bases("Desktop", "Documents", "Downloads", "Projects", "Developer")

    for base in search_dirs:
        if not base.exists():
            continue
        try:
            for root, dirs, files in os.walk(base):
                prune_dataless(root, dirs)
                f = Path(root) / ".DS_Store"
                if ".DS_Store" in files and not f.is_symlink():
                    total_size += disk_bytes(f.lstat())
                    count += 1
                    paths.append(str(f))
                if count >= 500:
                    break
        except (OSError, PermissionError):
            continue

    return {"name": ".DS_Store files", "size": total_size, "count": count, "paths": paths, "action": "delete"}


def _check_simulators():
    out, _, rc = run_cmd(["xcrun", "simctl", "list", "devices", "unavailable", "-j"], timeout=10)
    if rc != 0:
        return None
    try:
        data = json.loads(out)
        count = sum(len(devices) for devices in data.get("devices", {}).values())
        if count > 0:
            return {
                "name": f"Unavailable iOS Simulators ({count})",
                "size": 0,
                "count": count,
                "paths": [],
                "action": "simctl",
            }
    except (json.JSONDecodeError, KeyError):
        pass
    return None


def _check_go_cache():
    # GOMODCACHE is exactly what `go clean -modcache` removes: the downloads
    # AND the extracted modules (GOPATH/pkg/mod/cache alone is the smaller half).
    out, _, rc = run_cmd(["go", "env", "GOMODCACHE"], timeout=5)
    if rc != 0 or not out.strip():
        return None
    cache = Path(out.strip())
    if cache.exists():
        s = dir_size(cache)
        if s > 0:
            return {"name": "Go module cache", "size": s, "count": 1, "paths": [str(cache)], "action": "go_clean"}
    return None
