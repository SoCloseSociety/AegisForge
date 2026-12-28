"""Dev garbage collector for macmon."""

import json
import os
import shutil
import time
from pathlib import Path

from rich.panel import Panel
from rich.progress import Progress, SpinnerColumn, TextColumn
from rich.table import Table

from .config import load_config
from .platform_compat import prune_junctions, trash_refusal
from .utils import (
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
        if _trash_or_rm(p, permanent) and not p.exists():
            freed += size
    return freed


def run_gc(
    scan: bool = False,
    clean: bool = False,
    all_gc: bool = False,
    force_yes: bool = False,
    permanent: bool = False,
    json_out: bool = False,
):
    if not json_out:
        console.print(Panel("[bold]aegis gc[/] -- Dev Garbage Collector", border_style="yellow"))

    cfg = load_config()
    gc_cfg = cfg.get("gc", {})
    nm_stale = gc_cfg.get("node_modules_stale_days", 14)
    venv_stale = gc_cfg.get("venv_stale_days", 14)

    categories = []

    with Progress(SpinnerColumn(), TextColumn("{task.description}"), console=console) as progress:
        task = progress.add_task("Scanning dev garbage...", total=None)

        # npm cache
        progress.update(task, description="Scanning npm cache...")
        npm_cache = Path.home() / ".npm"
        if npm_cache.exists():
            s = dir_size(npm_cache)
            if s > 0:
                categories.append({"name": "npm cache (~/.npm)", "size": s, "count": 1, "paths": [str(npm_cache)], "action": "delete"})

        # pnpm store
        progress.update(task, description="Scanning pnpm store...")
        pnpm = Path.home() / ".pnpm-store"
        if pnpm.exists():
            s = dir_size(pnpm)
            if s > 0:
                categories.append({"name": "pnpm store", "size": s, "count": 1, "paths": [str(pnpm)], "action": "delete"})

        # yarn cache
        progress.update(task, description="Scanning yarn cache...")
        yarn = Path.home() / ".yarn/cache"
        if yarn.exists():
            s = dir_size(yarn)
            if s > 0:
                categories.append({"name": "yarn cache", "size": s, "count": 1, "paths": [str(yarn)], "action": "delete"})

        # bun cache
        bun_cache = Path.home() / ".bun/install/cache"
        if bun_cache.exists():
            s = dir_size(bun_cache)
            if s > 0:
                categories.append({"name": "bun cache", "size": s, "count": 1, "paths": [str(bun_cache)], "action": "delete"})

        # pip cache (location differs per OS)
        for pip_cache in _pip_cache_dirs():
            if pip_cache.exists():
                s = dir_size(pip_cache)
                if s > 0:
                    categories.append({"name": "pip cache", "size": s, "count": 1, "paths": [str(pip_cache)], "action": "delete"})
                    break

        # Stale node_modules
        progress.update(task, description="Scanning stale node_modules...")
        nm_result = _find_stale_node_modules(nm_stale)
        if nm_result["size"] > 0:
            categories.append(nm_result)

        # Stale venvs
        progress.update(task, description="Scanning stale venvs...")
        venv_result = _find_stale_venvs(venv_stale)
        if venv_result["size"] > 0:
            categories.append(venv_result)

        # __pycache__
        progress.update(task, description="Scanning __pycache__...")
        pycache_result = _find_pycache()
        if pycache_result["size"] > 0:
            categories.append(pycache_result)

        # Homebrew
        progress.update(task, description="Checking Homebrew...")
        brew_result = _check_homebrew()
        if brew_result:
            categories.append(brew_result)

        # Docker
        progress.update(task, description="Checking Docker...")
        docker_results = _check_docker()
        categories.extend(docker_results)

        # .DS_Store
        progress.update(task, description="Scanning .DS_Store files...")
        ds_result = _find_ds_store()
        if ds_result["size"] > 0:
            categories.append(ds_result)

        # Xcode DerivedData
        derived = Path.home() / "Library/Developer/Xcode/DerivedData"
        if derived.exists():
            s = dir_size(derived)
            if s > 0:
                categories.append({"name": "Xcode DerivedData", "size": s, "count": 1, "paths": [str(derived)], "action": "delete"})

        # iOS Simulators (unavailable)
        progress.update(task, description="Checking iOS Simulators...")
        sim_result = _check_simulators()
        if sim_result:
            categories.append(sim_result)

        # Go module cache
        go_result = _check_go_cache()
        if go_result:
            categories.append(go_result)

        # Cargo registry
        cargo_reg = Path.home() / ".cargo/registry"
        if cargo_reg.exists():
            s = dir_size(cargo_reg)
            if s > 0:
                categories.append({"name": "Cargo registry", "size": s, "count": 1, "paths": [str(cargo_reg)], "action": "delete"})

        progress.remove_task(task)

    if json_out:
        console.print_json(json.dumps(categories, default=str))
        return

    # Display
    total_size = sum(c["size"] for c in categories)
    total_count = sum(c["count"] for c in categories)

    table = Table(title="Dev Garbage Summary", border_style="yellow")
    table.add_column("Category", style="cyan", width=35)
    table.add_column("Items", justify="right", width=8)
    table.add_column("Size", justify="right", width=12)

    for c in sorted(categories, key=lambda x: x["size"], reverse=True):
        table.add_row(c["name"], str(c["count"]), format_size(c["size"]))

    table.add_row("[bold]TOTAL[/]", f"[bold]{total_count}[/]", f"[bold]{format_size(total_size)}[/]")
    console.print(table)

    if scan or total_size == 0:
        if total_size == 0:
            console.print("[green]No dev garbage found![/]")
        else:
            console.print("\n[dim]Preview only. Use --clean or --all to clean.[/]")
        return

    if all_gc:
        if confirm_action(f"Clean {format_size(total_size)} of dev garbage?", force_yes=force_yes):
            _execute_gc(categories, permanent, force_yes)
    elif clean:
        _interactive_gc(categories, permanent)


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

    console.print(f"\n[green bold]Total freed: ~{format_size(total_freed)}[/]")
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
        if confirm_action(f"  Clean {c['name']} ({format_size(c['size'])})?"):
            action = c.get("action", "delete")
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

    console.print(f"\n[green bold]Total freed: ~{format_size(total_freed)}[/]")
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
            if _latest_mtime([d / ".git/logs/HEAD", d / ".git/HEAD"]) >= cutoff:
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


def _find_stale_node_modules(stale_days: int) -> dict:
    cutoff = time.time() - (stale_days * 86400)
    total_size = 0
    count = 0
    paths = []

    # Search common project directories
    search_dirs = _search_bases("Projects", "Documents", "Desktop", "Developer",
                                "dev", "code", "src", "work", "repos")

    activity_markers = ["package.json", "package-lock.json", "pnpm-lock.yaml", "yarn.lock", ".git/HEAD"]

    for base in search_dirs:
        if not base.exists():
            continue
        try:
            for root, dirs, _files in os.walk(base):
                prune_junctions(root, dirs)
                if ".git" in dirs:
                    dirs.remove(".git")
                prune_dataless(root, dirs)
                if "node_modules" not in dirs:
                    continue
                # Never descend into node_modules -- also skips nested node_modules
                dirs.remove("node_modules")
                project = Path(root)
                nm = project / "node_modules"
                if nm.is_symlink() or not (project / "package.json").exists():
                    continue
                # Stale only if ALL activity signals are older than cutoff
                signals = [project] + [project / m for m in activity_markers]
                if _latest_mtime(signals) < cutoff and not _project_active(project, cutoff):
                    s = dir_size(nm)
                    total_size += s
                    count += 1
                    paths.append(str(nm))
                if count >= 100:  # Safety limit
                    break
        except (OSError, PermissionError):
            continue

    return {"name": f"Stale node_modules (>{stale_days}d)", "size": total_size, "count": count, "paths": paths, "action": "delete", "stale_cutoff": cutoff}


def _find_stale_venvs(stale_days: int) -> dict:
    cutoff = time.time() - (stale_days * 86400)
    total_size = 0
    count = 0
    paths = []

    search_dirs = _search_bases("Projects", "Documents", "Desktop", "Developer", "dev", "code")

    venv_names = {".venv", "venv", "env", ".env"}
    project_markers = [".git/HEAD", "pyproject.toml", "requirements.txt", "setup.py"]

    for base in search_dirs:
        if not base.exists():
            continue
        try:
            for root, dirs, _files in os.walk(base):
                prune_junctions(root, dirs)
                project = Path(root)
                prune_dataless(root, dirs)
                for name in list(dirs):
                    if name in (".git", "node_modules"):
                        dirs.remove(name)
                        continue
                    if name not in venv_names:
                        continue
                    d = project / name
                    # Guard: never touch non-venv ".env" dirs
                    if d.is_symlink() or not (d / "pyvenv.cfg").exists():
                        continue
                    dirs.remove(name)  # Don't descend into matched venvs
                    # Stale only if ALL activity signals are older than cutoff
                    signals = [project / m for m in project_markers] + [d / "bin", d / "Scripts"]
                    latest = _latest_mtime(signals)
                    if 0 < latest < cutoff and not _project_active(project, cutoff):
                        s = dir_size(d)
                        total_size += s
                        count += 1
                        paths.append(str(d))
                if count >= 50:
                    break
        except (OSError, PermissionError):
            continue

    return {"name": f"Stale venvs (>{stale_days}d)", "size": total_size, "count": count, "paths": paths, "action": "delete", "stale_cutoff": cutoff}


def _find_pycache() -> dict:
    total_size = 0
    count = 0
    paths = []

    search_dirs = _search_bases("Projects", "Documents", "Developer", "dev", "code")

    for base in search_dirs:
        if not base.exists():
            continue
        try:
            for root, dirs, _files in os.walk(base):
                # Not inside a venv: stale ones are a category of their own (the
                # same bytes would count twice), live ones need their bytecode.
                dirs[:] = [d for d in dirs if d not in (".git", "node_modules")
                           and not os.path.exists(os.path.join(root, d, "pyvenv.cfg"))]
                prune_dataless(root, dirs)
                if "__pycache__" in dirs:
                    dirs.remove("__pycache__")
                    d = Path(root) / "__pycache__"
                    if d.is_symlink():
                        continue
                    s = dir_size(d)
                    total_size += s
                    count += 1
                    paths.append(str(d))
                if count >= 200:
                    break
        except (OSError, PermissionError):
            continue

    return {"name": "__pycache__ dirs", "size": total_size, "count": count, "paths": paths, "action": "delete"}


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
