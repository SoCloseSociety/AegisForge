"""What `aegis clean` offers on Linux. Preview only: this module deletes nothing,
the shared cleaner moves the paths it returns to the Trash.

Rules, in order of importance:

* OPEN = NEVER OFFERED. The files, mapped libraries and working directories of
  every process this user can read are collected first; they are checked again
  right before the clean.
* AGE is the most recent of mtime, ctime and atime, a stamp in the future being
  ignored: an unpacked archive keeps old mtimes, a wrong clock writes future
  ones, and neither says when the file was last used here.
* ONLY A CACHE WE KNOW. A folder of ~/.cache is offered when its name is in
  ``KNOWN_CACHES`` or it carries the standard CACHEDIR.TAG. People and scripts
  keep work there too: an unknown folder is never offered, however old, nor is
  one that holds a git repository.
* A CACHE GOES AS A WHOLE, or not at all: only the folder of an application
  that touched nothing in it for ``CACHE_DAYS``. Single files taken out of a
  live cache (uv, browsers, model hubs) corrupt it. Models and browser builds
  that are slow to fetch again are never offered.
* BOUNDED: at most ``MAX_ENTRIES`` files and ``MAX_SECONDS`` per category; a
  folder not walked to the end is not offered.
* A BROWSER OR AN APPLICATION THAT RUNS keeps its cache: it is reported, with
  what closing it would give back. Cookies, history, passwords, sessions and
  offline pages are never looked at.
* ROOT-OWNED places (apt archives, system journal, core dumps) and the Trash
  itself are only REPORTED, with the command to run.
"""
from __future__ import annotations

import os
import re
import shutil
import stat
import time
from pathlib import Path

CACHE_DAYS = 30
THUMB_DAYS = 30
CRASH_DAYS = 7
TEMP_DAYS = 3
MAX_ENTRIES = 300_000
MAX_SECONDS = 15.0

# Under ~/.cache but not a throw-away cache: big downloads and build inputs.
KEEP_CACHES = {"huggingface", "torch", "whisper", "ollama", "ms-playwright", "puppeteer", "selenium", "electron",
               "electron-builder", "cypress", "thumbnails", "keyring", "ibus", "dconf", "gvfs", "doc", "at-spi",
               "restic", "borg"}
# Folders of ~/.cache written by a known program, which makes them again by itself.
KNOWN_CACHES = frozenset("""
    babl black cargo-binstall checkpoint-nodejs chromium com.github.johnfactotum.foliate composer
    darktable deno discord epiphany evince evolution flatpak fontconfig gegl-0.4 gimp gnome-calculator gnome-software
    go-build goldendict google-chrome gstreamer-1.0 inkscape jedi jna kdenlive krita libreoffice matplotlib
    mesa_shader_cache mesa_shader_cache_db microsoft microsoft-edge mozilla mpv mypy nautilus node node-gyp numba
    nvidia obexd opera packagekit parso pip pip-audit pipx pnpm poetry pre-commit prisma prisma-nodejs pylint pypoetry
    qtshadercache radv_builtin_shaders rhythmbox ruff shotwell spotify swc sxiv thunderbird totem tracker3 typescript
    uv vivaldi vlc wine winetricks yarn yay yt-dlp zoom
""".split())
_KEEP_SUFFIX = (".lock", ".pid", ".sock")
FUTURE_SLACK_S = 300


def _cache_root() -> Path:
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")


def _data_root() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")


REMOTE_FS = frozenset({"cifs", "smb3", "smbfs", "nfs", "nfs4", "9p", "ceph", "glusterfs", "afs"})


def last_use(st, now: float) -> float:
    """When the entry was last touched, from the stamps that can be believed.
    All of them in the future (clock put back) = "now": never old."""
    ok = [t for t in (st.st_mtime, st.st_ctime, st.st_atime) if t <= now + FUTURE_SLACK_S]
    return max(ok, default=now)


def _remote_mounts(proc: str = "/proc") -> tuple:
    """Mount points served by another machine or a user program (NAS, sshfs):
    asking about a file there can take seconds, or never answer."""
    out = []
    try:
        with open(f"{proc}/self/mounts", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                f = line.split()
                if len(f) > 2 and (f[2] in REMOTE_FS or f[2].startswith("fuse")):
                    out.append(re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), f[1]).rstrip("/") + "/")
    except OSError:
        pass
    return tuple(out)


class OpenFiles:
    """Everything this user's processes hold: (dev, inode) of open and mapped
    files, and the paths of open files and working directories."""

    def __init__(self, proc: str = "/proc"):
        self.inodes: set = set()
        self.paths: set = set()
        try:
            pids = [d for d in os.listdir(proc) if d.isdigit()]
        except OSError:
            pids = []
        remote = _remote_mounts(proc)
        for pid in pids:
            base = f"{proc}/{pid}"
            links = [f"{base}/cwd", f"{base}/exe", f"{base}/root"]
            try:
                links += [f"{base}/fd/{n}" for n in os.listdir(f"{base}/fd")]
            except OSError:
                continue                      # another user's process, or gone
            for ln in links:
                try:
                    target = os.readlink(ln)
                    if not target.startswith("/") or target == "/":
                        continue
                    self.paths.add(target)
                    if remote and (target + "/").startswith(remote):
                        continue              # the path is enough: nothing is cleaned there by inode
                    st = os.stat(ln)
                    self.inodes.add((st.st_dev, st.st_ino))
                except OSError:
                    continue
            try:
                with open(f"{base}/maps", encoding="utf-8", errors="replace") as fh:
                    for line in fh:
                        i = line.find("/")
                        if i > 0:
                            self.paths.add(line[i:].rstrip("\n"))
            except OSError:
                pass
        self._dirs = set()
        for p in self.paths:                  # every ancestor of something in use
            while len(p) > 1 and p not in self._dirs:
                self._dirs.add(p)
                p = os.path.dirname(p)

    def holds(self, path: str, st=None) -> bool:
        """Is ``path`` open, or does it contain something open?"""
        return path in self._dirs or (st is not None and (st.st_dev, st.st_ino) in self.inodes)


class _Budget:
    def __init__(self, entries: int = 0, seconds: float = 0.0):
        self.left = entries or MAX_ENTRIES
        self.end = time.monotonic() + (seconds or MAX_SECONDS)
        self.cut = False

    def spend(self) -> bool:
        self.left -= 1
        if self.left < 0 or (self.left % 256 == 0 and time.monotonic() > self.end):
            self.cut = True
        return not self.cut


def _files(top: str, budget: _Budget, skip=lambda path: False):
    """(path, lstat) of the regular files under ``top``: one device, no symlink."""
    try:
        dev = os.lstat(top).st_dev
    except OSError:
        return
    stack = [top]
    while stack:
        d = stack.pop()
        try:
            with os.scandir(d) as it:
                for e in it:
                    if not budget.spend():
                        return
                    try:
                        st = e.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    if stat.S_ISDIR(st.st_mode):
                        if st.st_dev == dev and not skip(e.path):
                            stack.append(e.path)
                    elif stat.S_ISREG(st.st_mode):
                        yield e.path, st
        except OSError:
            continue


def _old_files(tops, days: float, opened: OpenFiles, now: float, match=lambda name: True, skip=lambda path: False):
    """(size, paths, cut short?) of this user's own files unused for ``days``, not open."""
    size, paths, budget, uid = 0, [], _Budget(), os.getuid()
    for top in tops:
        for path, st in _files(str(top), budget, skip):
            name = os.path.basename(path)
            if (st.st_uid == uid and match(name) and not name.lower().endswith(_KEEP_SUFFIX)
                    and now - last_use(st, now) > days * 86400 and not opened.holds(path, st)):
                size += st.st_size
                paths.append(path)
    return size, paths, budget.cut


# someone's copy put aside among the caches: "tool-backup-20261120T142835Z"
_SET_ASIDE = re.compile(r"backup|sauvegarde|(^|[-_.])(bak|save|old)([-_.]|$)|(19|20)\d{6}", re.I)


def _known_cache(top: str) -> bool:
    if os.path.basename(top).lower() in KNOWN_CACHES:
        return True
    try:                                # https://bford.info/cachedir/
        with open(os.path.join(top, "CACHEDIR.TAG"), "rb") as f:
            return f.read(43) == b"Signature: 8a477f597d28d172789f06886806bc55"
    except OSError:
        return False


def idle_caches(opened: OpenFiles, now: float, root: Path | None = None) -> tuple[list[tuple[str, int]], bool]:
    """[(folder, bytes)] of the application caches nobody used for CACHE_DAYS."""
    root = root or _cache_root()
    out, budget, uid = [], _Budget(), os.getuid()
    try:
        tops = sorted(e.path for e in os.scandir(root) if e.is_dir(follow_symlinks=False))
    except OSError:
        return [], False
    limit = now - CACHE_DAYS * 86400
    for top in tops:
        if os.path.basename(top).lower() in KEEP_CACHES or _SET_ASIDE.search(os.path.basename(top)) \
                or not _known_cache(top) or opened.holds(top):
            continue
        size, seen, idle = 0, set(), True
        for path, st in _files(top, budget):
            if st.st_uid != uid or last_use(st, now) > limit or opened.holds(path, st) \
                    or "/.git/" in path or path.endswith("/.git"):
                idle = False
                break
            if st.st_nlink == 1 or (st.st_dev, st.st_ino) not in seen:
                seen.add((st.st_dev, st.st_ino))
                size += st.st_size
        if budget.cut:
            break
        if idle and size:
            out.append((top, size))
    return out, budget.cut


# ── Browsers and applications: caches rebuilt by themselves, only when closed ──

BUSY_S = 600                        # touched in the last ten minutes: being used, whatever /proc says
STALE_DOWNLOAD_DAYS = 7
# (name, profile folder, cache folder), relative to the home
BROWSERS = (
    ("Chrome", ".config/google-chrome", ".cache/google-chrome"),
    ("Chromium", ".config/chromium", ".cache/chromium"),
    ("Brave", ".config/BraveSoftware/Brave-Browser", ".cache/BraveSoftware/Brave-Browser"),
    ("Edge", ".config/microsoft-edge", ".cache/microsoft-edge"),
    ("Vivaldi", ".config/vivaldi", ".cache/vivaldi"),
    ("Opera", ".config/opera", ".cache/opera"),
    ("Firefox", ".mozilla/firefox", ".cache/mozilla/firefox"),
)
# Folder names that hold nothing but copies: no cookie, no history, no password, no offline page.
CACHE_NAMES = frozenset({"Cache", "Code Cache", "GPUCache", "DawnCache", "DawnGraphiteCache", "DawnWebGPUCache",
                         "GrShaderCache", "GraphiteDawnCache", "ShaderCache", "Media Cache", "cache2", "startupCache",
                         "CachedData"})


def _cache_folders(root: Path, depth: int) -> list[str]:
    """The folders of CACHE_NAMES under ``root``, at most ``depth`` levels down, never through a link."""
    out: list[str] = []
    try:
        subs = [e for e in os.scandir(root) if e.is_dir(follow_symlinks=False)]
    except OSError:
        return out
    for e in sorted(subs, key=lambda e: e.name):
        if e.name in CACHE_NAMES:
            out.append(e.path)
        elif depth > 1:
            out += _cache_folders(Path(e.path), depth - 1)
    return out


def _weigh(paths, opened: OpenFiles, now: float) -> tuple[int, bool, bool]:
    """(bytes, in use?, walked to the end?) of these folders."""
    size, busy, budget = 0, False, _Budget()
    for top in paths:
        busy = busy or opened.holds(top)
        for path, st in _files(top, budget):
            size += st.st_blocks * 512
            busy = busy or st.st_mtime > now - BUSY_S or opened.holds(path, st)
    return size, busy, not budget.cut


def program_caches(opened: OpenFiles, now: float, home: Path | None = None) -> list[dict]:
    """The caches of each browser and application: {name, size, count, paths,
    busy}. ``busy``: the program runs, so nothing of it may be offered."""
    home = home or Path.home()
    found = []
    for name, profile, cache in BROWSERS:
        found.append((f"{name} cache", home / profile, _cache_folders(home / cache, 3) + _cache_folders(home / profile, 3)))
    browsers = {(home / p.split("/")[0] / p.split("/")[1]) for _, p, _ in BROWSERS}
    try:
        apps = sorted(e.path for e in os.scandir(home / ".config") if e.is_dir(follow_symlinks=False))
    except OSError:
        apps = []
    for app in map(Path, apps):
        # an application built on a browser engine keeps these two side by side
        if app not in browsers and (app / "Local Storage").is_dir():
            found.append((f"{app.name} cache", app, _cache_folders(app, 1)))
    try:
        flatpaks = sorted(e.path for e in os.scandir(home / ".var/app") if e.is_dir(follow_symlinks=False))
    except OSError:
        flatpaks = []
    for app in map(Path, flatpaks):
        if (app / "cache").is_dir() and not (app / "cache").is_symlink():
            found.append((f"{app.name} cache", app, [str(app / "cache")]))
    out = []
    for name, profile, paths in found:
        if not paths:
            continue
        size, busy, whole = _weigh(paths, opened, now)
        if size and whole:
            out.append({"name": name, "size": size, "count": len(paths), "paths": paths,
                        "busy": busy or opened.holds(str(profile))})
    return out


def broken_shortcuts(home: Path | None = None, which=shutil.which) -> list[str]:
    """This user's menu entries whose program is gone. A program on a drive
    that may simply be unplugged is not gone."""
    from .linux_system import exec_binary, parse_desktop
    home, out = home or Path.home(), []
    away = ("/media/", "/run/media/", "/mnt/") + _remote_mounts()
    extra = os.pathsep.join([os.environ.get("PATH", ""), str(home / ".local/bin"), "/usr/local/bin", "/usr/bin", "/bin",
                             "/usr/games", "/snap/bin", "/var/lib/flatpak/exports/bin"])
    for f in sorted((home / ".local/share/applications").glob("*.desktop")):
        try:
            if f.is_symlink() or not f.is_file():
                continue
            e = parse_desktop(f.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        prog = os.path.expandvars(os.path.expanduser(exec_binary(e.get("Exec", ""))))
        if e.get("Type", "Application") != "Application" or not prog or "$" in prog:
            continue
        if prog.startswith("/"):
            gone = not prog.startswith(away) and not os.path.lexists(prog)
        else:
            gone = "/" not in prog and which(prog, path=extra) is None
        if gone:
            out.append(str(f))
    return out


def _on_tmpfs(path) -> bool:
    from .linux_vitals import _mounts
    return _mounts("/").get(str(path), ("", "", ""))[2] == "tmpfs"


def scan(say=lambda msg: None, now: float | None = None, temp_dirs=None) -> list[dict]:
    """The categories `aegis clean` may move to the Trash: {name, size, count, paths}."""
    now = now or time.time()
    say("Listing the files in use...")
    opened = OpenFiles()
    out = []

    def add(name, size, paths, cut=False):
        if paths:
            out.append({"name": name + (" (partial scan)" if cut else ""), "size": size, "count": len(paths),
                        "paths": paths})

    say("Scanning thumbnails...")
    size, paths, cut = _old_files([_cache_root() / "thumbnails"], THUMB_DAYS, opened, now,
                                  match=lambda n: n.endswith(".png"))
    add(f"Thumbnails (unused for {THUMB_DAYS} days)", size, paths, cut)

    say("Scanning application caches...")
    caches, cut = idle_caches(opened, now)
    add(f"Application caches (unused for {CACHE_DAYS} days)", sum(s for _, s in caches), [p for p, _ in caches], cut)

    say("Scanning browsers and applications...")
    listed = {p for r in out for p in r["paths"]}
    for r in program_caches(opened, now):
        paths = [p for p in r["paths"] if not any(str(up) in listed for up in Path(p).parents)]
        if not r["busy"] and paths:
            add(r["name"], r["size"], paths)

    say("Scanning old downloads of extensions and broken shortcuts...")
    size, paths, cut = _old_files(sorted((Path.home() / ".config").glob("*/CachedExtensionVSIXs")), STALE_DOWNLOAD_DAYS,
                                  opened, now)
    add(f"Extension installers already used ({STALE_DOWNLOAD_DAYS} days)", size, paths, cut)
    links = broken_shortcuts()
    add("Menu shortcuts to programs that are gone", sum(os.lstat(p).st_size for p in links), links)

    say("Scanning crash reports...")
    cfg = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    crash = [p for pat in ("*/Crash Reports", "*/Crashpad") for p in cfg.glob(pat)]
    size, paths, cut = _old_files(crash, CRASH_DAYS, opened, now, match=lambda n: n.endswith((".dmp", ".meta")))
    s2, p2, c2 = _old_files(["/var/crash"], CRASH_DAYS, opened, now, match=lambda n: n.endswith((".crash", ".upload")))
    add(f"Crash reports (older than {CRASH_DAYS} days)", size + s2, paths + p2, cut or c2)

    say("Scanning old logs and temporary files...")
    size, paths, cut = _old_files([Path.home() / ".local/state/log"], CRASH_DAYS, opened, now)
    add("User Logs (old)", size, paths, cut)
    if temp_dirs is None:
        from .platform_compat import temp_dirs as _td
        temp_dirs = _td()
    for tmp in temp_dirs:
        if _on_tmpfs(tmp):
            continue            # its Trash would be on the same tmpfs: nothing freed, one more inode per file
        # a folder with anything in use inside is a live working folder: skipped whole
        size, paths, cut = _old_files([tmp], TEMP_DAYS, opened, now, match=lambda n: not n.startswith("."),
                                      skip=lambda d, t=str(tmp): (os.path.dirname(d) == t.rstrip("/") and opened.holds(d))
                                      or os.path.basename(d).startswith(".") or os.path.exists(d + "/.git"))
        add(f"Temporary files in {tmp} (unused for {TEMP_DAYS} days)", size, paths, cut)
    return out


def still_idle(paths: list[str]) -> list[str]:
    """The previewed paths nothing opened since."""
    opened = OpenFiles()
    keep = []
    for p in paths:
        try:
            if not opened.holds(p, os.lstat(p)):
                keep.append(p)
        except OSError:
            continue
    return keep


# ── Reported only: root owns it, or it is the Trash itself ───────────────

def _tree_size(top, suffix: str = "") -> tuple[int, int]:
    size, n = 0, 0
    for path, st in _files(str(top), _Budget()):
        if path.endswith(suffix):
            size, n = size + st.st_blocks * 512, n + 1
    return size, n


INSTALLERS = (".deb", ".rpm", ".appimage", ".iso", ".img", ".dmg", ".pkg", ".exe", ".msi", ".apk")
INSTALLER_DAYS = 30


def report_only(root: str = "/") -> list[dict]:
    """[{name, size, count, command}] -- never touched by `aegis clean`."""
    r = Path(root)
    trash = _data_root() / "Trash"
    out = []
    now, opened = time.time(), OpenFiles()
    for c in program_caches(opened, now):
        if c["busy"]:
            out.append({"name": c["name"], "size": c["size"], "count": c["count"],
                        "command": "in use: close the program, then scan again"})
    size, paths, _cut = _old_files([Path.home() / "Downloads"], INSTALLER_DAYS, opened, now,
                                   match=lambda n: n.lower().endswith(INSTALLERS))
    if paths:
        out.append({"name": f"Installers in Downloads (unused for {INSTALLER_DAYS} days)", "size": size,
                    "count": len(paths), "command": "your files: look in ~/Downloads"})
    for name, top, suffix, cmd in (
            ("APT package archives", r / "var/cache/apt/archives", ".deb", "aegis clean --system"),
            ("System + user journal", r / "var/log/journal", ".journal", "aegis clean --system"),
            ("Core dumps", r / "var/lib/systemd/coredump", "", "`coredumpctl list` says what crashed, then aegis clean --system"),
            ("Trash", trash / "files", "", "gio trash --empty")):
        size, n = _tree_size(top, suffix)
        if n:
            out.append({"name": name, "size": size, "count": n, "command": cmd})
    return out


# ── `aegis clean --system`: what only the administrator can remove ───────

JOURNAL_DAYS, DUMP_DAYS = 14, 3


def system_junk(root: str = "/", now: float | None = None) -> list[dict]:
    """[{name, size, count, command}]: the size is what the command really frees."""
    r, now = Path(root), now or time.time()
    dumps = r / "var/lib/systemd/coredump"

    def old(top, days, match):
        files = [st for path, st in _files(str(top), _Budget())
                 if match(os.path.basename(path)) and (days == 0 or now - st.st_mtime > (days + 1) * 86400)]
        return sum(st.st_blocks * 512 for st in files), len(files)
    out = []
    for name, (size, n), cmd in (
            ("APT package archives", old(r / "var/cache/apt/archives", 0, lambda f: f.endswith(".deb")), ["apt-get", "clean"]),
            (f"Journals older than {JOURNAL_DAYS} days", old(r / "var/log/journal", JOURNAL_DAYS, lambda f: "@" in f),
             ["journalctl", f"--vacuum-time={JOURNAL_DAYS + 1}d"]),
            (f"Core dumps older than {DUMP_DAYS} days", old(dumps, DUMP_DAYS, lambda f: f.startswith("core.")),
             ["find", str(dumps), "-xdev", "-maxdepth", "1", "-type", "f", "-name", "core.*", "-mtime", f"+{DUMP_DAYS}",
              "-delete"])):
        if n:
            out.append({"name": name, "size": size, "count": n, "command": cmd})
    return out


def run_system(scan=False, force_yes=False, json_out=False, call=None, root: str = "/") -> int:
    """Show, ask, then run each command as the administrator. These files do not go to the Trash."""
    import json
    import subprocess
    import sys

    from .platform_compat import no_window
    from .utils import confirm_action, console, format_size, log_action
    rows = system_junk(root)
    if json_out:
        print(json.dumps(rows))
        return 0
    if not rows:
        console.print("[green]No old system file to remove.[/]")
        return 0
    for r in rows:
        console.print(f"  {r['name']}: {format_size(r['size'])}, {r['count']} file(s)", markup=False)
        console.print(f"    {' '.join(r['command'])}", style="dim", markup=False)
    if scan:
        console.print("\n[dim]Preview only. Without --scan it asks, then uses the administrator password.[/]")
        return 0
    if not confirm_action(f"Remove {format_size(sum(r['size'] for r in rows))} for good (not to the Trash)?",
                          force_yes=force_yes):
        return 0
    ask = [] if os.geteuid() == 0 else ["sudo"] if sys.stdin.isatty() else ["pkexec"]
    # sudo and pkexec ask for the password on the terminal or in their own window, never on stdin
    call = call or (lambda argv: subprocess.run(argv, timeout=600, stdin=subprocess.DEVNULL, **no_window()).returncode)
    failed = 0
    for r in rows:
        try:
            rc = call(ask + r["command"])
        except (OSError, subprocess.TimeoutExpired) as e:
            rc = str(e)
        failed += rc != 0
        console.print(f"  {r['name']}: " + ("done" if rc == 0 else f"failed ({rc})"), markup=False)
    left = sum(r["size"] for r in system_junk(root))
    freed = max(0, sum(r["size"] for r in rows) - left)
    console.print(f"Freed {format_size(freed)}.")
    log_action("clean_system", f"freed {format_size(freed)}")
    return 1 if failed else 0
