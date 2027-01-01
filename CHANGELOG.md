# Changelog

All notable changes to AegisForge (formerly macmon) are documented here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- **`aegis relief`** (`macmon_core/relief.py`): closes the Gradle and Kotlin build servers nobody uses any more. They hold gigabytes for hours, and the next build starts a new one by itself. One goes only when nobody is connected to it and it did nothing for 30 minutes (10 when memory is short); editors, terminals, AI sessions, browsers and emulators are never looked at. `--install` runs it every two minutes on Linux and Windows.
- **The pressure regulator runs on macOS and Windows** (`macmon_core/pressure_host.py`), with the same rules: work started by a coding agent gets a lower priority, the biggest group is suspended while the system reports a memory shortage (2 minutes at most) and then goes on. What is suspended is written down first, so a crash still ends in a resume. Tried on a real Mac and a real Windows PC.
- `aegis pressure --install` starts it now and at every login on the three systems, `--uninstall` stops it and resumes everything.
- **`aegis memory`** (`macmon_core/memory.py`): who holds the memory by application, windows and AI sessions included, with shared pages divided and swap counted (Linux). It names what an ended AI session left behind, and emulators, test browsers, build daemons and development servers that do nothing. It closes nothing.
- **`aegis checkup`** (`macmon_core/checkup.py`): security, health, junk files, developer leftovers, memory and startup in one report, most serious first, with the command for each. It changes nothing, and a part that could not be read is said so.
- `aegis clean` on Linux: caches of closed browsers and applications (Flatpak included), extension installers already used, menu shortcuts to programs that are gone. A program that runs keeps its cache, and the report says what closing it would give back. Old installers in Downloads are reported, never offered.
- `aegis clean` on Windows offers the shortcuts of the Start menu and the desktop whose program is gone from a fixed disk. On Windows and macOS it reports, without touching them, old installers in Downloads and the size of the Trash.
- The page's Clean view offers the caches of package managers, never ticked in advance, and shows what was left alone and why.
- `aegis health` on Linux: processor and disk are judged by the time programs waited for them, with the names of the busiest programs, instead of the length of the queue.
- `aegis gc` lists the big stores of your tools (models, Gradle, uv, pnpm, test browsers, Android devices) with the command that empties each. It never removes them.

- **`aegis clean --system`** (Linux): package archives, journals older than two weeks and old crash dumps, shown first, removed with the administrator password.
- The page has a "Full checkup" card: the same report as `aegis checkup`.

### Changed
- `aegis gc` leaves the `__pycache__` of the projects you work on. Virtual environments and stopped containers, which do not come back by themselves, are shown apart: `--clean` asks for each, `--all` leaves them, and the package list of a removed environment is kept in `~/.macmon/venvs`.
- macOS: a full clean checks which files are open and leaves what a program uses.
- Windows: old temporary folders go whole or not at all, one Recycle Bin entry instead of thousands.
- `aegis gc` finds projects wherever they are, data disks included, and visits them once instead of three times. `gc.project_dirs` adds folders.
- After a clean, the tools say that the files are in the Trash and that emptying it gives the space back.
- `aegis gc` skips a cache that a running program uses (Linux).

### Fixed
- `aegis memory` could hang for ever on macOS: the exact figure of a process is no longer asked there, the resident size is shown and said as such.
- **The pressure regulator could pause an AI session** started as `claude.exe` (the npm package, on Linux too) or through Node: only `claude` was known. Every name is recognised now, in the group it already sits in as well.
- The pressure regulator paused the biggest group even when it did nothing, an idle build server most of the time, which relieved nothing. Groups that work are now paused first.
- The page used up to a whole processor core: endless animations repainted the window 60 times a second. An alert now moves three times and stays, and nothing moves in a window that is hidden, in the background or left alone for a minute.
- `aegis gc` did not see the recent commits of a git worktree and could call its dependencies unused.
- macOS: a full clean offered the cache of a browser that was open, alone or inside its parent folder. It is now left alone and reported, and a browser started after the scan is skipped.
- Linux: a dated copy or a backup kept in `~/.cache` was offered as an unused cache.
- `aegis checkup` names what a security finding is about.
- Windows: an action refused by the local page could lose its answer, whatever the reason of the refusal.

## [1.7.0] - 2026-12-29

### Added -- your phone, set up properly
- **`aegis phone`** (`macmon_core/phone.py`): battery and settings of an Android phone over USB or Wi-Fi debugging. It shows a plan (what each setting is, what it should be, why) and changes nothing without `--apply`. Each change is read again, so a phone that keeps its own value is never reported as done; `--undo` puts every original value back. Matters of taste are listed apart and need `--with ID`.
- **Android app 0.10.0**, redesigned: a drawing of the phone you can touch part by part, battery level and temperature over 24 hours or 7 days, what fills the storage, previews of the files before cleaning, a settings page that shares its list with `aegis phone`, live widget previews, French and English, and a layout for unfolded screens.

### Added -- a crowded Linux workstation stays usable
- **`aegis pressure --watch`** (`macmon_core/pressure.py`): every 5 seconds, heavy work started by coding agents (or already at nice 10+) moves to a low-weight group, and the biggest group is paused while the machine stalls on memory (2 minutes at most, the oldest group always runs). It starts the machine's own clean-up unit when memory gets short (`--relief`) and says what it did in a notification. It frees an application blocked by its own crash reporter (every window of an editor hung after its graphics process crashed). It ends nothing else; `--undo` resumes everything. The guard only knew a few indexers and did nothing on a machine at load 90 with a full swap.
- `packaging/linux/`: the user service, and `desktop-first.sh`, which puts the display server and the session ahead of everything else.

### Changed
- The page's fan turns at 4 images per second instead of the screen's full rate.

### Added -- settings that follow the machine, graphics cards, open ports
- **Alert lines fit the machine** (`macmon_core/autotune.py`): memory, swap, disk, AI sessions and "swarm" lines come from the cores, memory, swap and system disk really present. A value in `sentinel.conf` or the machine policy still wins; `"autotune": false` turns it off. The app colours its figures with the same lines.
- **Graphics cards** (`macmon_core/gpu.py`, NVIDIA on Linux / Windows, AMD on Linux): load, memory and temperature in the console, `aegis health` and the app. Alerts near the card's own slowdown temperature, and when a card stops answering. A sleeping laptop card is not woken up.
- `aegis ports` lists every port another machine can reach, with the program and its user (`--all`, `--json`). It only looked at ten fixed numbers and showed an empty table on a machine with many services. `aegis network` names the owner of other users' sockets where public facts allow it.

- `aegis privacy` on Linux and Windows: recent files, thumbnails, shell and REPL histories. `known_hosts` is left alone there.

### Changed
- The guard is automatic on Linux (`act`): same short allow-list, same reversible steps, no kill.
- `aegis docker --prune` keeps volumes: they hold data. `--prune --volumes` removes the unused ones.

### Fixed -- wrong alarms and missed facts, measured on a busy workstation
- Ollama: recent versions run models in `llama-server`, which was not recognised, so a model at work was called idle and could be unloaded. A model kept loaded on purpose is left alone, one on a graphics card no longer counts as system memory, and "idle" needs ten quiet minutes.
- `aegis disk` and `aegis bigfiles` read folders in parallel and answer within a minute, saying so when something was too big to finish; they ran for minutes on a home with millions of files. `bigfiles /` also looks at the other volumes and at the near folders first; `disk /` names the volumes it did not count; a folder you may not open says "no access" instead of 0. Paths are shown whole.
- `aegis health`: an empty temperature header on the motherboard (a fixed 127 C) is no longer an overheating machine, and the disk line is the one the alerts use.
- macOS, seen on a real Mac: swap is judged in GB (the file grows on demand, so 72 % of it meant 2 GB), `adb` reaching a phone on its own port is not a backdoor, and one remote tool made of two programs counts once.
- The last English phrases of the French page are translated.
- A high load is an alert on Linux only when programs really wait for a processor (PSI), not when background work queues.
- `aegis health`: a few finished processes, or a machine never cleaned, no longer cost points. A remote-access tool with two processes counts once.

### Changed -- the app, the icon, the notifications
- **Home screen: a drawing of the machine.** Click the processor, the memory, the disk, the overflow or the shield to see what it is doing and act on it. Security and Watch show only what needs a look; ports, paths, pids and commands are folded. Readable from 300 px wide to 200 % scale, dark and light.
- **AegisForge.app shows the same page as every other system**, in the system's web view: it opened an older English Qt window without any of the changes below. The app is several times smaller; the Qt window stays as a fallback (`WITH_QT=1`). It remembers the language, the theme and the last section (they were forgotten at each launch), and the macOS menu bar speaks the user's language.
- **French and English**, following the system, with a switch in the sidebar.
- **New icon** (chrome shield, obsidian plate, ember coal), in the same family as the other Forge apps. `scripts/make_icons.py` makes every size: macOS, Windows, Linux, the page, Android adaptive / round / monochrome / notification.
- **Notifications** (`macmon_core/notices.py`): each alert says what happens and what to do, without pid, command or jargon, in the user's language, with the AegisForge name, icon and urgency (toast on Windows, `notify-send` on Linux, the branded applet on macOS). While a condition lasts, reminders space out (15 min, 30 min, 1 h ... 12 h): 8 a day at most instead of 96. A notification leaves by itself after a few seconds (an hour on Android), urgent ones included; the app keeps the list. `notify_lang` forces a language; `{page}` in `notify_env` lets a desktop open the page that answers the alert.
- `macmon_core/local_actions.py`: opt-in actions for a desktop that shows the page without pywebview (off by default; `packaging/sentinel-os/zz_actions.py`).

### Fixed -- app and packaging
- The page said "All clear" with a full swap: the verdict now follows the worst part of the machine.
- `pip install` and `install.sh` shipped no `assets/`: the app page was missing.
- Linux cleaner: it no longer freezes when a program holds files open on a NAS that is slow or switched off.
- Processes: the Close button was cut off at the default window size.
- On a login named like a protected program, every process under that home folder was protected.
- The process list showed "No processes" while it was still loading.

### Fixed -- macOS and safety-core audit
The suite and every read-only command were run on a real Mac (macOS 26, Apple silicon). Removals, the Trash and iCloud flags are only faked, in `tests/test_mac_audit.py`.
- **Wrong target.** No cleaner removes a folder that is, or contains, a mounted volume, the home folder or a parent of it. Temp scans stop at another volume (`hdiutil attach -mountrandom /tmp`) and need an old ctime too: a file just extracted with a 2019 mtime is not old. Logs, temp files, stale projects, duplicates and broken links are re-checked right before removal.
- `ports --free` kills listeners only. The `lsof` fallback also matched clients, so freeing 3000 could kill the browser showing the page. macOS's own holders (ControlCenter on 5000) are left alone, and a process that cannot be read is no longer called dead and SIGKILLed.
- `sweep` no longer deletes `yarn.lock`, `Cargo.lock` and the like found in the home folder: a lock file with content other than a PID is a document. Orphan and daemon PIDs are checked for reuse.
- `gc`: a project counts as stale only if no source file changed and nothing was committed. Editing `src/` did not count before, so the `node_modules` of an active project could go.
- `dupes`: never looks inside macOS packages (`.photoslibrary`, `.app`, `.sparsebundle`, ...), and evicted iCloud files are really skipped (the check used a constant Python does not have). `--broken-symlinks` leaves browser and editor lock links alone.
- `uninstall`: keeps the data of another installed app (Chrome Canary when removing Chrome), kills only processes running from the bundle (VS Code runs as `Electron`), and never matches a bare vendor such as `com.apple`.
- `clean`: Zoom's local databases, Safari's WebsiteData and the VS Code / Cursor `.obsolete` lists are no longer default caches. `--module xcode` leaves the Archives to `--module xcode_archives`.
- `startup`: `--delete` goes to the Trash, else to `~/.macmon/removed-startup`, and changes nothing without permission. A `launchctl disable` override shows as Disabled, a loaded idle job as Loaded, `sudo aegis` targets the calling user, and a malformed plist no longer aborts the list.
- `security`: a custom SIP configuration, a disabled Gatekeeper, FileVault while encrypting and a failed connection probe are no longer reported as a pass or a wrong failure. `--block-ip` refuses loopback and `/0`; `--unblock-ip` says when pf was not updated.
- **Measuring.** Sizes are bytes on disk: a sparse `Docker.raw` or an evicted iCloud file no longer shows its apparent size. Hardlinks count once across `aegis disk`, and crash reports, browser caches and bytecode in venvs are no longer counted in two categories.
- `install.sh` restores the previous install when a step fails. `build_dmg.sh` stamps the real version and leaves `AegisForge.app` in `dist/`. `build_aegisforge.sh` fails when codesign fails.

### Added -- Windows parity: security audit, startup, uninstall, health, cleaner
- `aegis security` on Windows: antivirus state (Defender or the registered product), firewall profiles (policy over local value), BitLocker, UAC, Windows Update + pending restart, Remote Desktop (NLA), SMBv1, listening ports, Secure Boot, suspicious startup items and processes. Registry first, PowerShell with a timeout only where no registry value exists, never translated text. What cannot be read is N/A, not scored, and lowers `coverage`. Read-only: no `--apply`. The app's Security tab and the 6-hourly sampler audit use it too.
- `aegis startup` on Windows: Run / RunOnce keys, startup folders, scheduled tasks; broken and suspicious items. Disable / enable write Task Manager's own per-user flag; machine-wide items and tasks are shown only.
- `aegis uninstall` on Windows: installed programs from the registry; the vendor uninstaller starts only after a confirmation `--yes` does not skip; leftover folders are listed, never removed.
- `aegis health` on Windows adds pending restart, drive health, broken startup items and the other fixed drives. A row that could not be read is not scored.
- `aegis clean` on Windows: crash dumps, error reports, caches of closed browsers (never cookies or logins). `aegis auto` maps to the sentinel.

### Fixed -- Windows
- Sentinel task: never ran on battery (Task Scheduler's default for `schtasks /sc minute`), flashed a console window every minute after a pip / pipx install, and every ping / PowerShell child opened one too.
- Alerts: an idle PC raised "runaway process: System Idle Process"; a crafted process name could run PowerShell code through the notification text; latency was never read on a non-English Windows; a BOM in `sentinel.conf` made the whole file ignored.
- Kill / suspend / free-port: `csrss`, `winlogon`, `lsass`, `svchost`, `explorer`, PID 4 and the user's own shell are now protected. `Code.exe` and `node.exe` get their category (VS Code was not recognised as an IDE, so not protected). `aegis nice` maps to priority classes instead of failing with WinError 87. `sweep` no longer treats a process it may not read as a dead port holder (all systems).
- Cleaner: the walkers followed directory junctions out of the temp folder; freshly unpacked files with old dates, live PyInstaller folders and opened Outlook attachments were cleaned; a file on a network or removable drive was deleted for good instead of skipped. `aegis dupes` entered AppData and downloaded online-only OneDrive files.
- The disk figure followed the current drive instead of the system drive. Command output in the OEM code page and redirected output no longer crash. `aegis config --edit` opens Notepad when EDITOR is unset. The guard can pause and resume, and `sentinel.state` is locked.

### Fixed -- Linux: true figures, inodes, memory stall, a safe cleaner, a lighter sampler
- **Disk**: the sampler, `health`, `report` and the dashboard only looked at `/`. Every real volume is now measured once (bind mounts and btrfs subvolumes of one device count once) and the one closest to full is reported by name. New: **inodes**, for every volume and a tmpfs `/tmp`, with thresholds and hysteresis (`inode_pct` 85, `inode_critical_pct` 95, `vol_used_pct`, `vol_hysteresis_pct`).
- **Swap**: with PSI, a large idle swap (typically zram) is no longer an alert; swap alerts need tasks stalling on memory, or swap almost exhausted. New `stall` finding on PSI memory "full". Without PSI the previous rule applies, zram counted for the RAM it takes.
- **`aegis clean`**: offered the 20 biggest folders of `~/.cache` whole, in use or not, and aged files by mtime alone. It now offers whole application caches unused for 30 days, old thumbnails, crash reports and temporary files; age is the last of mtime / ctime / atime (future stamps ignored), an open file is never offered (checked again before the clean), every walk is bounded. APT archives, the journal, core dumps and the Trash are reported with the command to run.
- **Security audit**: ports published by Docker bypass the input firewall and are now flagged; failed logins are read from `sshd-session` (OpenSSH 9.8+, Debian 13); commented nftables rules, a failed nftables service and an IPv4-only policy are no longer a pass; a `Match` block that re-opens passwords, `ssh.socket`, `APT::Periodic::Enable "0"` and a masked `apt-daily-upgrade.timer` are seen; unreadable sudoers / sshd includes are "unknown", not a pass.
- `aegis disk` / `bigfiles` stay on one device on Linux (`/` also walked every other disk and the network shares). `disk`, `bigfiles`, `network`, `gc` and `clean` `--json` print only JSON. `network --listening` shows listeners owned by other users.
- `aegis uninstall` no longer moves the settings of an app to the Trash when the removal is only printed (apt, pip) or failed.
- The 60 s sampler reads `/proc` directly: about 0.68 s -> 0.25 s of CPU per sample with ~900 processes, same table.

### Added -- Linux parity: security audit, startup, uninstall, health, systemd timer, the guard
- `aegis security` on Linux: a real audit (nftables / ufw / firewalld default policy, listening sockets and what binds them, effective sshd settings with Include + first-value-wins + Match, AppArmor / SELinux, unattended-upgrades + pending security updates, LUKS on the data filesystems, failed logins from the journal, sudoers ownership / modes / NOPASSWD ALL, world-writable PATH entries, Secure Boot + kernel lockdown, fail2ban, suspicious processes, remote-access tools) scored /100 with a `coverage` count: what needs root reads as N/A, never as a pass. `--json` prints pure JSON. `--apply` (root) runs only low-risk, reversible fixes; SSH and firewall stay hints.
- `aegis startup` on Linux: systemd system + user units and XDG autostart (user overrides system, OnlyShowIn / NotShowIn, broken Exec, suspicious Exec). Disable / enable are reversible and user-level only (a `Hidden=true` override, `systemctl --user`); system units are printed, never changed.
- `aegis uninstall` on Linux: apt (manual), flatpak, pipx and pip --user installs; removes user-level installs only and moves leftovers to the Trash.
- `aegis health` on Linux adds memory pressure (PSI), OOM kills, extra data volumes (/home, /persist), hwmon temperatures against each sensor's own critical point (amdgpu included) and failed systemd units.
- `aegis sentinel --install` on Linux uses a systemd --user timer (cron only as the fallback); a machine-wide unit in /usr/lib/systemd/user is honoured (pause = user mask). Machine-wide defaults can ship in `/etc/aegis/sentinel.json` (the user's `sentinel.conf` still wins). `notify_cmd` / `notify_env` route alerts to a desktop's own notification helper. Each sample writes `~/.macmon/status.json`; on Linux the sampler re-runs the security audit every 6 h and alerts on a new failure.
- `aegis guard`: safe autonomous remediation of runaway processes. Allow-list only, protect-lists win (names, command lines, systemd units, other users, PID 1, aegis itself), renice -> pause (always resumed) -> terminate only when opted in, dry-run logged before every action, rate-limited, `--undo`. Default `dry-run` on Linux, `off` elsewhere (macOS behaviour unchanged).
- The guard never leaves a process paused and never hides an undo it could not do: the pause record is written (atomic tmp + replace, under an flock on `sentinel.state`) BEFORE the SIGSTOP, and no record means no SIGSTOP; a transient systemd --user timer sends SIGCONT on its own; each sample resumes a stopped allow-listed process of this user that has no record (in every mode); `aegis sentinel --pause` / `--uninstall` undo first; the sampler's last write keeps the guard section that is on disk. A renice is done only when it can be restored (root, or the target's RLIMIT_NICE), otherwise the guard skips it (logged once) and goes to the pause. `--undo` / `--mode off` report every change they could not revert, in red, and keep its record.
- `aegis web`: serve the read-only dashboard on 127.0.0.1 (for a desktop's own app window).

### Changed -- Renamed to AegisForge; CLI `aegis`, `macmon` kept as an alias
- The product, the repo and the command are now **AegisForge** / `aegis` (owner decision 2026-10-15). The distribution was already `aegisforge`; `[project.scripts]` now declares `aegis = "macmon:app"` and keeps `macmon = "macmon:macmon_alias"` for at least one release.
- `macmon` runs the same CLI with byte-identical stdout; on an interactive terminal it prints ONE rename line on stderr. A scheduled `macmon sentinel --sample` (launchd / cron / schtasks, stderr off a terminal) stays silent, so cron never mails it every minute. `install.sh` installs both wrappers (`/usr/local/bin/aegis` + `/usr/local/bin/macmon`, the latter marked with `AEGISFORGE_INVOKED_AS=macmon`). It replaces only its own wrapper (or our console script) and skips, untouched, any other `aegis` / `macmon` already there, a symlink included (an Intel Homebrew link would otherwise be written through into its Cellar).
- The Sentinel scheduler (`sentinel.find_macmon`) prefers an `aegis` launcher only when the file is provably ours (it names `macmon.py` or imports `from macmon`), so an unrelated `aegis` binary on PATH is never scheduled; otherwise it falls back to the `macmon` launcher exactly as before.
- Every printed hint, panel title and notification now says `aegis <command>` / AegisForge. Nothing else moves: state stays in `~/.macmon/`, the LaunchAgent labels (`co.soclose.macmon.*`), the pf anchor, the sudoers file, the notifier bundle id, the Python modules (`macmon.py`, `macmon_core`) and every file path are unchanged -- zero import breakage, existing installs keep working.
- GitHub URLs moved to `SoCloseSociety/AegisForge` (README badges and clone commands, `pyproject.toml` URLs, the Android self-update manifest `MANIFEST_URL` and the `apkUrl` it serves; release asset names are unchanged). GitHub redirects the old URLs. README leads with the no-install one-liner `uvx --from git+https://github.com/SoCloseSociety/AegisForge aegis gc --scan`. CI also installs the package and runs `aegis` and `macmon`.

### Changed -- AegisForge.app bundle is ~3.5x smaller
- `build_aegisforge.sh` now slims the frozen app: `--collect-all PySide6` bundled ALL of Qt (QtWebEngineCore alone ~285 MB, plus Qt3D / Quick / Qml / Multimedia / Charts / the Assistant/Designer/Linguist dev apps + the QML runtime), none of which a Qt Widgets app imports. The build prunes every framework, Python binding and plugin outside a keep-list (QtCore/Gui/Widgets + DBus/Svg/Network/PrintSupport/OpenGL + the cocoa platform plugin) before codesign: **~650 MB -> ~185 MB**. Verified the slimmed app still launches with all seven sections.
- The bundle also carries its real version now (`CFBundleShortVersionString`/`CFBundleVersion` stamped from `macmon.__version__`; PyInstaller left it 0.0.0).

## [1.6.0] - 2026-10-03

### Fixed -- the Security quarantine password prompt now works
- Quarantine's firewall block ran `socketfilterfw` via `sudo -n`, which a windowed app can never answer -- the macOS password dialog appeared and nothing happened. A user-initiated privileged action now goes through the native authorization dialog: `utils.admin_run(commands)` runs one or more argv commands under a SINGLE `osascript "do shell script ... with administrator privileges"`, so the password the user types actually authorizes and RUNS the command. Every argument is shell-quoted then AppleScript-escaped (no value is a shell or AppleScript token); off macOS it falls back to `run_cmd(sudo=True)`. The background sampler still uses `sudo -n` (it must never block on a dialog). The protected-target / never-touch guards are unchanged and run first; a cancelled prompt is reported (the process was still killed). +5 injection/cancel/fallback tests.

### Changed -- AegisForge.app is now a TRUE native app (no webview)
- The desktop app is a real **PySide6 / Qt** application (native widgets), not a WKWebView wrapper, cross-platform (macOS + Windows). New package `macmon_core/app_native/`: `theme.py` (QSS built from the `aegis.C[]` / `--af-*` brand palette, dark + light with an Auto/Dark/Light toggle persisted via `QSettings`), `widgets.py` (cards, vital bars, SVG-free ring, tables with the `PROTECTED` badge, stepper, confirm dialog, toasts, opt-in switches), `sections.py` (the same seven sections + funnels), `window.py` (sidebar + `QStackedWidget` + nav), `workers.py` (a `QThreadPool` model -- the UI thread never calls the engine; every read/action runs on a pool thread and returns via a queued `Signal`).
- It **reuses the engine unchanged**: actions go through `app_api.Api` in-process (every guardrail holds -- protected set, recycled-PID, never_touch + acknowledged override, SIGTERM-only, preview-first/Trash-first clean, dangling-only prune, the four opt-in keys, WebKit/own-tree refusal, name-safe verdicts), reads are `app_webui`'s dict builders on a worker. No engine module changed for the UI.
- `aegisforge_app.py` launches the native app by default and falls back to the pywebview window, then the menu-bar agent, if PySide6 (or pywebview) is absent. `build_aegisforge.sh` bundles PySide6 (+ shiboken6); the `[app]` extra adds `PySide6` (primary) with pywebview/rumps/pyobjc kept as the macOS fallback. The `macmon` CLI never depends on any of it.
- `tests/test_app_native.py` (offscreen Qt): the 7 sections build and switch, the default api is the real guarded `app_api.Api`, nothing mutates on construction or navigation (only a funnel's confirm step acts), the theme mirrors the brand palette, and a worker result arriving after its owner widget died is dropped, never raised.

### Performance + Security -- engine optimization pass
- `utils.run_cmd` is argv-only (never a shell), passes `stdin=subprocess.DEVNULL` (a child inheriting a windowed/closed stdin can block forever) and enforces `sudo -n` on every privileged call via `_sudo_argv` (fails fast instead of hanging on an unseen prompt); all engine plumbing routes through it (no direct `subprocess.run` in the hot paths, asserted).
- The sentinel sampler scans the process table exactly ONCE per sample (was rescanning), and `aegis.observe_table` reuses the passed table.
- `security._security_checks` runs its independent read-only probes concurrently with a result list IDENTICAL in content, order and score to the sequential run (asserted) -- a real wall-clock win on the multi-subprocess scan.
- `cleaner` does one `lstat` per entry (no `stat`+`is_file` double call), never follows symlinks, keeps the protected-temp guard. No `shell=True` anywhere (asserted). New `tests/test_engine_hardening.py` (38 tests) locks the subprocess, concurrency and guard invariants. No guardrail weakened.

### Changed -- PyPI distribution name
- The package publishes on PyPI as **`aegisforge`** (the product brand): the `macmon` name on PyPI is held by an unrelated project. The CLI command stays `macmon`, the import package stays `macmon_core` -- only `pip install <name>` changes (`pip install aegisforge`). `twine check` passes on the sdist + wheel; a fresh-venv install exposes the working `macmon` command.

### Documented -- Full Disk Access for the app
- Runtime-testing the FROZEN `AegisForge.app` (not just the CLI / the dev server, which inherit the terminal's access) surfaced that a **Disk** analysis of a macOS-protected folder (Documents / Desktop / Downloads) blocks on the TCC gate when the app lacks Full Disk Access -- the walk cannot complete and holds a scanner slot. The build cannot grant TCC, so this is documented (README) and the "scanner busy" message now points at *System Settings > Privacy & Security > Full Disk Access*. Accessible paths (`/usr/local`, `/Applications`, ...) are unaffected, as is the CLI.

### Fixed -- residual polish
- A signal / quarantine verdict is no longer flipped by the target's NAME: a process called `error-reporter` (name contains "error") reported a successful kill as failed, and one called `killed-daemon` could report a failure as success. The engine's outcome check now strips the echoed name before looking for its markers (`macmon_core/app_api.py: _outcome`).
- The app theme toggle only ever persists `dark` / `light` to `localStorage` (an unknown value is dropped, not stored forever).

## [1.5.1] - 2026-09-30

### Fixed -- second adversarial pass

A second Fable audit confirmed 8 of the v1.5.0 audit fixes real and found two that missed their headline scenario, plus a UI gap and a disk-walk alignment.

- **The app never signals its own WKWebView renderer.** The v1.5.0 own-process-tree guard was a no-op on macOS: `com.apple.WebKit.WebContent` / `.GPU` / `.Networking` are XPC services under launchd (ppid 1), never children of the app, so the ancestry walk never reached them and the Processes tab offered Kill / Suspend on the very process drawing the window. The bridge now refuses the `com.apple.WebKit.*` family outright (`macmon_core/app_api.py`); the CLI can still reach one by PID.
- **Auto-reap spares a relative-path worker.** `names_user_script` required the home path in the cmdline, but `nohup python scheduler.py &` carries only a relative name -- so the exact audit scenario was still auto-reapable. It now matches a script extension on any argv token via `os.path.splitext` (not a substring, so `.py` no longer matches `.pyenv`, `.sh` `.ssh`, `.rb` `.rbenv`) and does not require the home path.
- **The Security tab shows the OS-gate message** instead of a `null/100` ring when `security_dict` is gated off macOS (`assets/webui/app.js`).
- **`_disk_entries` prunes the shared mount set below `/` too** (`SKIP_MOUNTS`, shared with `_scan_big_files`), so `disk("/System")` no longer double-walks the data volume through the `/System/Volumes/Data` firmlink.
- Enter on the disk-path box respects the in-flight-walk disabled state (no key-repeat scan storm). Suite: 686 tests.

## [1.5.0] - 2026-09-30

### Changed -- AegisForge.app design system
- **One palette, three surfaces.** `assets/webui/app.css` is now a real design system: the brand tokens (`--af-*`, verbatim from `macmon_core/aegis.py` `C[]` and the AegisForge brand kit `palette.md`) feed a semantic layer (`--bg/--surface/--border/--text/--muted`, `--accent` mint / `--action` ember, `--sev-ok|info|low|medium|high|critical`, tints), a modular type scale, a 4-based spacing scale, radii, elevation, motion (durations + easings) and z-index tokens. Components only reference semantic tokens, so the Rich console and the app share one palette (the suite asserts every `aegis.C` hex is in the stylesheet).
- **Dark and light, coherent.** The brand ground is the default; the kit's light ramp (deep mint `#0EA5A0`, cooled ember `#C2410C`) applies under `prefers-color-scheme: light` and can be forced either way from a sidebar Auto / Dark / Light toggle (`data-theme` on `<html>`, remembered in localStorage). `<meta name="color-scheme">`, explicit body background.
- **Components refined:** sidebar brand lockup + mono eyebrow tagline, nav with key hints (1-7) and the brand mono mark as the Sentinel icon; top bar with severity-tinted worst pill (critical pulses), tone-dotted vital chips, a sample-age pill and a `READ-ONLY` pill when there is no bridge; vitals with a severity top rule, trend arrow, progressbar bar and end-dotted sparklines; health ring with glow; data tables with a `PROTECTED` lock badge; severity / status badges; the funnel stepper with connectors, done ticks and `aria-current="step"`; confirm modal with icon, focus trap, Escape / backdrop cancel and focus restore; toasts with icon and dismiss; ember opt-in switches; primary / ghost / danger / warn buttons with icons and one focus-visible ring everywhere.
- **States as components:** skeleton (shimmer) loading for every section, table row skeletons, empty states with icon + hint, error boxes with Retry, `body.is-stale` dims the vitals when the sample is old, engine-unreachable is surfaced in the top bar.
- **Responsive:** icon rail under 860px, bottom tab bar under 640px, 16px gutters, `minmax(0,1fr)` grids and in-card horizontal scroll for tables -- no horizontal page scroll at phone width (verified at 390px, dark and light).
- **Accessibility + motion:** skip link, labelled sections, sr-only labels on every control, `role="switch"` / `tablist` / `progressbar`, arrow-key navigation in the sidebar and Docker tabs, `prefers-reduced-motion` honoured.
- **Offline and sink-free, still.** No `@font-face`, `@import`, `url()` or remote reference of any kind (IBM Plex when installed locally, the system UI face otherwise); icons are inline SVG paths on `currentColor`; every node is still built with the text-only `h()` helper (no `innerHTML` anywhere), the CSP is unchanged.
- **Bridge contract:** every signal echoes `process_guard()`'s `ct` as `(pid, create_time, override)`; quarantine now runs the same guarded-acknowledgement funnel as kill and passes `(pid, ct, override)`.
- Fixed: the Clean stepper flipped every step to "done" on first render (`classList.toggle(name, undefined)` toggles instead of forcing).
- Tests: `tests/test_app_design.py` locks the palette mirror, both themes, the offline / no-sink invariants, read-only affordances, a11y hooks, responsive rules and the html / css / js structural contract (every id the script touches exists, every static class it emits is styled).

### Fixed -- adversarial audit of v1.4.0 + cross-platform

A Fable adversarial audit of the app, verified on real Windows (Python 3.14) and macOS.

- **The js_api bridge holds its guardrails harder** (`macmon_core/app_api.py`). `resume_process` accepts the page's uniform `(pid, ct, override)` call (it was crashing with a `TypeError`, so SIGCONT never reached a suspended process). `quarantine` now holds the same guard as `kill` -- it escalates (SIGTERM -> SIGKILL + a firewall block), so a `never_touch` process (fleet sshd, an agent session, an IDE, a container) is refused unless acknowledged via `override`, and `process_guard` returns `create_time` so the recycled-PID check runs. Signals also refuse AegisForge's own process tree (the WKWebView renderer / helpers) -- suspending one would freeze the app window, and the plain protected set never named them. `sentinel_set_auto` coerces through `aegis._bool`, so an OFF-looking string (`"no"`, `"off "`, `"None"`, `"0.0"`) can no longer switch a remediation level ON. `clean_execute` rejects a non-list `ids` and runs the whole check-and-consume under the engine lock (a preview cannot be executed twice nor wiped by a concurrent scan). `purge_ram` is macOS-gated.
- **The loopback server refuses cross-site requests** (`macmon_core/app_webui.py`). A page on another origin could point an `<img>`/`fetch` at `127.0.0.1` -- the browser fills a loopback `Host`, so the Host gate alone passed it and (though no bytes are readable) the walk still ran. Requests labelled `Sec-Fetch-Site: cross-site` are now refused. `/api/disk` and `/api/bigfiles` share a bounded semaphore so a burst cannot spawn unbounded `os.walk`s, and `security_dict` is macOS-gated like the CLI (off macOS the checks all read "could not check" and the tab would have shown a confident ~95/100 on an uninspected box).
- **`never_touch` / `family_of` match protected paths on Windows** (`macmon_core/aegis.py`). A Windows cmdline mixes separators (`os.path.expanduser` keeps the tail's `/`, e.g. `C:\Users\User\.claude/hooks/x.js`), so the `\`-only home-infra prefixes and the forward-slash automation patterns never matched: a Claude / `.claude` / `.ollama` infra process (and a puppeteer cache path) would not have been protected on a Windows fleet node. Matching is now separator-agnostic.
- **Auto-reap spares a socketless home-script worker.** A periodic worker (`nohup python scheduler.py &`) that sleeps minutes between runs, reparented to PID 1 with a proven-dead parent and no socket, is indistinguishable from a hung leak within a bounded idle window -- with `auto_reap_orphans` ON it could be SIGTERMed mid-sleep. AUTO-reap now leaves any leak running a user script under the home directory for manual `--reap-orphans` (a leaked headless browser stays the auto target); the human-confirmed manual path still reaps it.
- **`_scan_big_files` skips the same mount points as `_disk_entries`** (`/proc`, `/dev`, `/Volumes`, `/System/Volumes`, ...): a scan of `/` no longer hits `/proc/kcore` or double-walks the data volume through the firmlink.
- Suite: 682 tests (was 611), green on macOS and on Windows / Python 3.14 (9 macOS-only skips).

## [1.4.0] - 2026-09-30

### Added -- AegisForge.app is a complete multi-section app
- **Seven sections, one window.** `AegisForge.app` grew from a single read-only status page into a native desktop app (pywebview/WKWebView, served from `assets/webui/`): a sidebar with the ember-shield brand + navigation, a top bar with live vitals chips and a global worst-severity indicator, and a real view per section -- **Overview** (CPU/RAM/swap/load/disk bars + sparklines from the sampler's history, the FORGE anticipation lines, health score ring, recent alerts), **Processes** (search, sort, per-row Kill / Suspend / Resume, protected rows shown as `PROTECTED` with no buttons, Purge RAM), **Clean** (a four-step funnel: Scan -> itemized Review with checkboxes -> Confirm -> Done "freed X"), **Security** (scored scan with pass/warn/fail findings + fix hints, a quarantine funnel), **Docker** (overview stats, containers / images / volumes / disk-usage tabs, a guarded dangling-only prune), **Disk** (top-level usage bars, big-files table with Reveal in Finder), **Sentinel** (sampler ACTIVE/STOPPED with Pause / Resume, FORGE trends, the five detectors, the four opt-in auto-remediation switches -- default OFF, each ON flip confirmed with an acknowledgement -- and the thresholds).
- **Funnels, never silent actions.** Every mutating action is an explicit multi-step state (idle -> working -> review -> confirming -> running -> done/error) with a confirm modal, a result toast and the engine's own outcome line. Opened in a plain browser tab (no bridge) the page is read-only and says so; every action control is disabled.
- **Actions go through pywebview's `js_api` bridge only** (`macmon_core/app_api.py: Api`), which exists inside the app window and nowhere else -- the loopback HTTP server stays GET-only and read-only (`/api/status`, `/api/history`, `/api/health`, `/api/processes`, `/api/security`, `/api/docker`, `/api/disk`, `/api/bigfiles`, `/api/sentinel`; all Host-gated, `nosniff`, a CSP with `'self'`-only script sources). WKWebView on macOS 26 returns bridge results as JSON strings: the page parses every result. Guardrails hold through the bridge: kill / suspend / resume / quarantine refuse `processes._is_protected_target` and a recycled PID (create_time check); a process the sweep-style `aegis.never_touch` guard names (IDE, agent, LLM runtime, container, the fleet, a user app) needs the acknowledgement the modal shows; kills are SIGTERM via `processes.kill_process`; cleaning executes only the categories the last preview produced, Trash-first through `cleaner._trash_or_rm` (`permanent` is never passed; a stale preview must be re-scanned); the docker prune is `docker image prune -f` (never `-a`, never volumes); only the four `auto_*` keys can be flipped, through the sentinel's own writer.
- **No HTML-string sink.** The page builds every node with a text-only helper (no `innerHTML` / `insertAdjacentHTML` anywhere; the suite asserts it), so a hostile process name or alert line is inert by construction.
- Engine data collectors extracted so the app and the CLI share one implementation (CLI output unchanged): `processes.collect_processes`, `security._security_checks`, `docker_mgr._overview_data/_containers_data/_images_data/_volumes_data` + `_docker_prune_dangling`, `disk._scan_big_files/_disk_entries`, `cleaner._scan_all` (+ `_execute_clean` returns the bytes freed), `security._quarantine_process(force_yes=)`.
- Tests: `tests/test_app_api.py` (the bridge's guardrails, engine mocked) + the page / static / read-endpoint suite in `tests/test_app_webui.py` -- 611 tests.

## [1.3.0] - 2026-09-30

### Fixed -- pre-release audit
- **`sweep` no longer SIGTERMs live listening dev servers.** `_kill_orphans` classified any `ppid==1` dev process as an orphan; a backgrounded `node`/`next-server`/`vite` whose shell exited (still LISTENing) was killed. Candidates now pass `aegis.never_touch` + `aegis._in_service` (LISTEN/ESTABLISHED/unknown -> spared), the same guard the AegisForge reaper already had; the table reports "N live/listening server(s) spared".
- **The protected-target blacklist is now enforced on every kill path.** `_is_protected_target` (PID <= 1, self, parent shell, launchd/kernel_task/WindowServer/loginwindow/Finder/Dock/SystemUIServer) guarded only `_find_process`; it now also guards `kill --category`, the dashboard digit-kill, `security --quarantine`, and the uninstaller's process kill -- each refuses `os.getppid()` / Finder / loginwindow. `macmon kill --category <c>` also works without a dummy target.
- `macmon nice <target> -5` now parses (negative, priority-raising values were unreachable).
- `security` SSH check uses an anchored regex, so a commented `#PasswordAuthentication yes` in the stock `sshd_config` no longer WARNs on every default install.
- `docker --json` now emits JSON (it was accepted and ignored); `docker logs` includes stderr (containers that log to stderr no longer show "No logs"); `dashboard --refresh` overrides the config; `ports` / `ports --free` are psutil-first so they work on Windows/Linux without `lsof`; `startup --disable` persists (`launchctl disable`, not just `bootout`).

### Added
- `macmon --version` (and `-V`); `__version__` in `macmon.py`, pyproject at 1.3.0.

### Added -- AegisForge proactive layer
- **AegisForge branding layer (user-facing only).** The sentinel now presents as *AegisForge -- fleet health, forged*: a Rich theme (`macmon_core/aegis.py: AEGIS_THEME`, tokens ground/surface/text/dim/mint/ember/amber/sky/critical/ok) drives the console and status panels, notifications are titled "AegisForge: ...", and the macOS notifier applet carries the AegisForge icon (`assets/aegisforge.icns`, `assets/macmon.icns` kept as fallback). The engine keeps its name everywhere that matters: the `macmon` CLI and console script, the `macmon_core` package, `macmon.py`, the LaunchAgent labels and the notifier bundle identifier are unchanged (Sentinel vendoring, PyPI and the notification permission all key on them).
- **Anticipatory detectors** (`macmon_core/aegis.py`), computed by the 60s sampler over the metrics.jsonl history so they alert on *trajectory*, not just level. All ON by default, notify-only:
  - *swap climbing*: swap already high and rising fast enough to cross `swap_critical_gb` within `swap_eta_min` -- "Swap 5.7 GB, +0.30 GB/min, reaches the 8 GB critical line in ~8 min", naming the biggest RSS holders. Fires only *before* the line; past it the absolute alert owns the incident.
  - *memory pressure climbing*: the same contract on RAM%.
  - *load catastrophe*: load1 above `load_factor` x logical cores for `load_sustain` consecutive samples, naming the top CPU offenders.
  - *process swarm*: a rapidly growing family -- headless browsers (puppeteer / playwright / Chrome for Testing / any browser binary run `--headless`) or any executable whose instance count jumps -- with the spawner named by walking the parent chain ("59 headless browser processes (+35 in 5 min), spawned by node shoot.mjs (pid 4242)"). Alert-only by construction.
  - *leaked orphans*: dev processes (headless browsers, node incl. next-server, python) reparented to PID 1 whose parent the sampler **watched die**, counted and trended.
  - The console gained a **FORGE** panel (slope, ETA, sustained load, swarm growth + spawner, proven/unproven orphans) and the verdict line gained trajectory flags (SWAP^, RAM^, LOAD, SWARM, LEAKS). Each sample now also records `ncpu`, family counts, per-executable counts, orphan counts, top-3 CPU and top-2 RSS.
- **Opt-in auto-reap of leaked orphans** (`auto_reap_orphans`, default **false**; `--enable-auto --reap`, manual `--reap-orphans`). Reaps ONLY processes that are under PID 1 *and* whose parent is proven dead by lineage (an earlier sample saw the live parent, a later one sees it exited / zombie / PID reused), in the dev families, outside the never-touch set, idle (< 1% CPU, itself and its descendants) for `reap_idle_samples` samples, with no ESTABLISHED TCP connection (unknown => skip), still under PID 1 at signal time -- and only with SIGTERM. A dead process-*group* leader is deliberately NOT accepted as proof: on macOS every launchd/brew-services job (e.g. `ollama serve`) and the Android emulator look like that.
- New sentinel config keys (see README): `trend_window`, `swap_trend_min_gb`, `swap_slope_gb_min`, `swap_eta_min`, `ram_trend_min`, `ram_slope_pct_min`, `ram_eta_min`, `load_factor`, `load_sustain`, `swarm_window`, `swarm_headless_min/growth/max`, `swarm_floor`, `swarm_min`, `swarm_growth`, `orphan_alert_min`, `auto_reap_orphans`, `reap_idle_samples`, `reap_families`, `reap_max`.
- 137 new tests (`tests/test_aegis.py`, suite total 309) covering the slope/ETA math, family classification, the never-touch set, lineage proof (including PID reuse and zombie parents), every detector in its incident and healthy scenarios, the first-deploy "no growth claim against old-format history" guard, and the safety invariants: notify-only default, the swarm path has no kill primitive (source-level check + `os.kill`/`psutil.Process.*` tripwires), only lineage-proven leaks are reapable, every reap guard blocks individually, SIGTERM only, protected processes are never leaks even when reparented.

### Added -- AegisForge.app (native macOS menu-bar app)
- A native macOS menu-bar app, built like the fleet's Sentinel.app (PyInstaller `--windowed`, ember-shield icon, `LSUIElement` agent, ad-hoc codesign). `macmon_core/app_menubar.py` is a `rumps` app that is the menu-bar FACE of the same engine -- it does not sample or remediate on its own: it reads what the 60s LaunchAgent sampler wrote (`metrics.jsonl` + the alerts log), runs the Aegis trend detectors on those rows, and shows a status glyph (tinted by worst severity) plus a dropdown with live CPU/RAM/swap/load, the FORGE anticipation lines, recent alerts, and explicit actions (open dashboard, clean, purge, pause/resume). No action is ever auto-invoked; nothing auto-kills a workload.
- `build_aegisforge.sh` builds `dist/AegisForge.app` (`--dmg` optional); `aegisforge_app.py` is the frozen entry point. `rumps`/`pyobjc` are an OPTIONAL `[app]` extra -- the public `macmon` CLI still installs and runs with the core deps alone (no GUI dependency).
- **Visible native window.** A menu-bar `LSUIElement` agent shows no window, so the app looked like it "didn't open". AegisForge.app now opens a real native window (**pywebview / WKWebView**, Dock icon -- the fleet's Sentinel model), rendering a branded self-contained dashboard served on `127.0.0.1:9137` (`macmon_core/app_webui.py`; own port, never the fleet Sentinel's 9101/9102; falls back to a free port; loopback-only, read-only). It uses a local HTTP origin (never `file://`) and plain `fetch()` (not pywebview's `js_api`, sidestepping the macOS 26 js_api-returns-strings pitfall). The page auto-refreshes vitals, the FORGE anticipation, recent alerts and a sample-age/STALE badge. **The shipped window app is window-only and read-only**: it has no menu bar and no action of its own -- clean / purge / pause / resume are run from the `macmon` CLI (`macmon clean --all`, `macmon purge`, `macmon sentinel --pause|--resume`). Only the menu-bar FALLBACK (when pywebview is absent: the agent opens the dashboard in the browser) carries the action items.
- Tests: `tests/test_app_menubar.py` + `tests/test_app_webui.py` cover severity/title/menu, the resilient `gather()`, the action-to-subcommand wiring (frozen in-process vs dev launcher), and the web layer (branded HTML, `/api/status` JSON, loopback-only bind, port fallback).

### Safety (AegisForge)
- The never-touch set is applied before any other judgment: PID <= 1, macmon's own process and parent shell, the hardened `_is_protected_target` names, other users, IDEs (VSCode/Cursor/Zed/Xcode and their helpers), Claude/codex/MCP sessions and native hosts, `~/.claude` `~/.codex` `~/.cursor` `~/.vscode` `~/.ollama` `~/.macmon` infrastructure, ollama and local LLM runtimes, Sentinel/NeoBot/fleet (WireGuard, sshd), VMs and containers, terminals/shells/multiplexers, anything under /System, /usr/libexec, /usr/sbin, and the user's apps under /Applications (except a browser binary running `--headless`, which is an automation instance, not an app anyone is looking at). A process with a live parent is never signalled, whatever the swarm looks like.

### Fixed -- AegisForge audit fixes (adversarial review of the first .app build)
- **(high) Frozen-app actions relaunched the app.** `AegisForge.app` ran every action as `[sys.executable, macmon.py, ...]`; in the PyInstaller bundle `sys.executable` is the app itself and `macmon.py` is not shipped, so Clean / Purge / Pause / Resume each opened a second AegisForge. Frozen, the actions now call the engine in-process on the worker thread (`cleaner.run_cleaner(all_clean=True, force_yes=True)`, `processes.purge_ram()`, `sentinel.pause()` / `resume()`); in dev mode they prefer the installed `macmon` launcher (`sentinel.find_macmon()`: PATH, then install.sh's `/usr/local/bin/macmon`, Homebrew, `~/.local/bin`) and fall back to this interpreter on the repo's `macmon.py`. The outcome (the CLI's last printed line) or the failure is always notified -- never silent. "Open live dashboard" uses the same lookup with a shell-quoted, AppleScript-escaped command. The comment claiming `purge` shows a GUI password prompt was false: it runs `sudo -n purge`, which fails fast without the `--setup-purge` sudoers rule. Found on the way: an in-app Resume would have registered a LaunchAgent pointing at `<bundle>/.venv/bin/python`; `_sample_cmd()` now falls back to the installed launcher and `_schedule_install` refuses to register a job with nothing runnable (a checkout keeps using its own venv).
- **(high) Reap safety gap: an idle backgrounded dev server counted as a proven leak.** The connection check only looked at ESTABLISHED, so with `auto_reap_orphans` on, a `node` / `python` server sitting on a LISTEN socket between two requests (parent proven dead, idle) got SIGTERM. `_in_service(pid, family)` now treats a LISTEN or bound unix socket as "in service" for every family but `headless` (puppeteer's remote-debugging Chrome stays the intended target), asks for `kind="all"`, and reads an unknown family as a server. The invariant now reads "never a workload with a live parent or an active/listening socket" (docstrings, `--enable-auto` text, README).
- **(medium) The menu ranked every finding "info".** It read `.severity` / `.sev` but `aegis.Finding` exposes `.level`; the test stand-in had `.severity`, so the tests false-passed. `_finding_severity` reads `.level` first, the tests use real `Finding`s, and the title mark no longer depends on a swap figure.
- **(medium) The dropdown leaked menu items every tick and showed `live:N` keys as titles.** rumps keys separators `SeparatorMenuItem_<n>`, so the prefix filter never removed them (unbounded NSMenu growth). `render_live` deletes exactly the keys it inserted last tick and sets each item's display title after insertion (unique keys, so identical lines cannot collide); the regression test drives a real rumps Menu for 8 ticks and checks the NSMenu item count.
- **(medium) The app read `sentinel.conf` with `tomllib`.** The file is JSON, so every owner threshold was silently ignored; it now reuses `sentinel._conf()`.
- **(medium) `run_sample` lost its state on a bad row.** An exception in the anticipation, remediation or auto-reap stage aborted the sample after the record was written but before `sentinel.state` was persisted: every alert just fired re-fired each minute and every idle streak reset. Each stage is fenced on its own and a failure is written to the alerts log as an `error:` line; `aegis.trends` is null-tolerant (`ts`, `orph`, `fam` / `pc`, `topn` / `toprss`, `leakn`, numeric fields).
- **(medium) Flags read by raw truthiness.** `"auto_reap_orphans": "false"` (or `"off"`, `"0"`) switched reaping ON, the same for `auto_trim_fleet` / `auto_purge` / `auto_unload_ollama`, and a bare-string `reap_families` widened to all families. `aegis._bool` coerces every auto_* flag (false words -> False, true words -> True, anything else -> the default, off) and `reap_families` narrows a malformed value to nothing.
- (low) The dropdown shows the sample age (`sample 3m ago`, `/ STALE` past 180 s); recent alerts and the console's alert tail are tail-read (`sentinel._tail_lines`) instead of slurping the log on the main thread; the swarm growth label uses the real span (`+40 in 2 min`) when the history is shorter than the window; "Clean caches" confirms via a rumps alert before running.
- 72 new tests (suite total 394): `tests/test_app_menubar.py` rewritten on real `Finding`s (40 tests: frozen in-process dispatch that must never spawn `sys.executable`, launcher lookup and quoting, outcome notifications, JSON conf, tail-read alerts, sample age, confirmation, the live block on a real rumps Menu), plus in-service / LISTEN semantics, config coercion, `run_sample` resilience and sample-command tests in `tests/test_aegis.py`. The safety invariants (default never reaps; live-parent / listening never reaped; the swarm path never signals) are all still locked.

### Fixed -- AegisForge web/window audit (adversarial review of the native-window build)
- **(medium) The window advertised actions it could not reach.** The page footer said "actions live in the menu bar", but the pywebview window app HAS no menu bar (the rumps menu only exists on the pywebview-absent fallback), so Clean / Purge / Pause / Resume were unreachable from the shipped app and the copy lied. Decision: the window stays a read-only dashboard -- no action endpoint was added to the web server (a mutating POST on a loopback port is exactly what a DNS-rebinding page would drive). The footer, the `app_webui` / `aegisforge_app` docstrings and this changelog now say so: actions are run from the `macmon` CLI; the menu-bar fallback keeps its items.
- **(medium) `/api/status` answered any `Host`.** A DNS-rebinding page (a hostname the attacker flips to 127.0.0.1) could read the host telemetry from the browser. `_Handler` now refuses any request whose `Host` hostname (port stripped) is not `127.0.0.1` / `localhost` with a 403, before routing; every response carries `X-Content-Type-Options: nosniff`. The page always fetches with the loopback Host, so nothing legitimate changes.
- **(low) A NaN vital froze the page silently.** `json.dumps` emitted a bare `NaN`, `JSON.parse` threw, and the page kept showing the last good numbers as if live. The status body is now dumped with `allow_nan=False`; the failure fallback carries `"age_label": "engine error", "stale": true` so the one broken case is flagged STALE, not shown as live.
- **(low) Severity interpolated unescaped.** Server side, a finding's severity is whitelisted to `critical/high/medium/low/info/ok` (else `info`); client side, `escapeHtml()` is applied to the severity as well as the text and alert sinks. Regression tests round-trip `<img src=x onerror=alert(1)>` and `</script>` verbatim through the JSON and assert the escaper is on every sink.
- **(low) The fallback path could bind two servers.** `run_window` started its own server and the menu-bar fallback (`_ensure_web`) another. Both now go through one cache (`app_webui.ensure_server` / `stop_server`); `run_window` shuts the server down (`shutdown()` + `server_close()`) in a `finally` when the window closes or pywebview fails.
- (low) `_Handler.timeout = 10`: a stalled client no longer pins a handler thread for good.
- (cosmetic) `build_aegisforge.sh`: the comment claimed `pyinstaller-hooks-contrib`'s pywebview hook pulls the cocoa backend; that hook is Windows-only -- on macOS `--collect-all webview` does it. Comment fixed; hooks-contrib stays installed.
- 53 new tests in `tests/test_app_webui.py` (suite total 455): Host gate (403 for a foreign Host, 200 for `127.0.0.1` / `localhost`, `host_allowed` cases), nosniff, NaN -> valid JSON flagged stale, severity whitelist + XSS sinks, read-only (no mutating handler, POST -> 501), the shared server cache and `run_window` teardown, the connection timeout, and the honest footer.

### Added
- A pytest test suite (172 tests, hermetic: no network, no live subprocess, tmp_path + monkeypatch + a real PTY only) covering the pure formatters, the cross-platform layer, the size parsers, the security helpers (lsof field-anchoring, suspicious-port classification, pf IP validation and exact-token rule matching), the gc cache/mtime helpers, and the audited safety behaviors as regressions (dashboard ESC-drain on a real PTY, `_trash_or_rm` never escalating a Trash failure to permanent deletion across all four modules, the uninstall path-traversal guard, the kill/suspend protected-target blacklist, the sentinel fleet-trim config clamps, the duplicates keeper, the Python 3.11 guard).
- CI runs the suite on macOS, Ubuntu and Windows (Python 3.11 and 3.13); a `[test]` extra (`pip install -e ".[test]"`) pulls in pytest.

### Security / Safety (guardrail audit)
- **(hard gap) Dashboard key readers did not actually drain ESC sequences on a real terminal.** They read via a buffered `sys.stdin.read(1)`, which pulls the whole `ESC [ F` into a userspace buffer and returns `ESC`; `select()` then sees the kernel buffer empty and the drain loop exits, so the trailing `[`/`F` leaked into the next poll as fake shortcuts (End -> Focus mode quits apps + `purge`, with no confirmation). Both readers now use `os.read(fd, 1)` so `select()` and the read share the same kernel buffer; locked by a real-PTY regression test (the old `_FakeStdin` test could not reproduce buffering and gave false assurance).
- **(hard gap) `macmon uninstall .` / `..` resolved to `/Applications` and `/`.** The leftover scan built the target path from the raw argument, so a path-like name pointed at real directories that `--permanent -y` would `rmtree`. A new `_valid_app_name` guard rejects any name containing a separator, a `..` segment, or nothing but dots/spaces.
- **(hard gap) `suspend`/`nice`/`kill` by name could hit system-critical processes.** Name matching had no blacklist and the PID path only excluded macmon itself, so `macmon suspend <short string>` could SIGSTOP `loginwindow`/`Finder`/`Dock`/the parent shell, and a raw PID 1 was allowed. `_find_process` now refuses PID <= 1, macmon's own process and its parent shell, and a protected-name set; `suspend` also confirms per match (it had no confirmation at all) and gained a `--yes` flag.
- **(hardening) Sudoers rule now derives the user from `pwd.getpwuid(os.getuid())`** as its comment always claimed, instead of `getpass.getuser()` (which trusts `$USER`/`$LOGNAME`). The injection-rejecting regex was already the effective guard; this removes the spoofable input entirely.
- **(hardening) `sweep` no longer classifies package-manager services as orphans.** Executables under `/opt/homebrew`, `/usr/local`, `/opt/local` and `/nix` are spared, so a Homebrew-managed `ollama serve` / node / python service is never killed as a stray.
- **(hardening) Sentinel fleet-trim config is clamped.** `fleet_keep` and `idle_samples` are read through helpers that floor them at 1 (and fall back to defaults on garbage), so a `0` in the config can no longer disable the guard that spares the session you are actively using.

### Fixed
- `gc` reported a wildly inflated size for "Docker dangling images" -- it labeled the entry dangling and ran only `docker image prune -f`, but sized it with `docker system df`'s total Images reclaimable (what `prune -a` would free, every unused image). On a busy machine this overstated the reclaimable space by 100x+ (e.g. 20.8 GB shown vs ~120 MB actually freed). It now sums the dangling images' own sizes, matching what the safe prune reclaims. Found by dogfooding the tool on a real 65-container host.
- `security` Docker audit missed the most common root container: an implicit-root container reports an empty `Config.User`, and the space-split dropped that trailing empty field, so the "ROOT USER" finding never fired for it. The inspect fields are now pipe-delimited and an empty user is treated as root.
- `uninstaller` permanent delete reported success (and counted the freed bytes) even when `rmtree(ignore_errors=True)` left the path behind; it now returns whether the path is actually gone, matching the other modules' `_trash_or_rm`.
- `health` battery check fabricated a "100% / 0 cycles" pass on Windows/Linux laptops (cycle count and capacity come from macOS `system_profiler` only); it now abstains off-macOS.
- `sweep` had two latent off-macOS crashes: `_clean_dead_ports` used the Unix-only `signal.SIGKILL` (now falls back to `SIGTERM`), and `_kill_orphans` called the POSIX-only `psutil.Process.terminal()` (now guarded).
- `autopilot` daemon leaked a SQLite/WAL connection on any cycle where a rule raised (the connection was closed only on the success path); the rule body is now wrapped so the connection always closes.

### Changed
- The internal package was renamed `modules/` -> `macmon_core/` so a `pip install` no longer drops a generic top-level `modules` package into site-packages (which would collide with any other project shipping the same name). The `macmon.py` entry point, the console script, and every command invocation are unchanged; verified end-to-end by building the wheel and running the installed `macmon` console script from a neutral directory.
- Removed a dead `SUSPICIOUS_PROCESS_NAMES` import (and its no-op `try/except ImportError`) from the autopilot miner rule; the rule's own miner/pool-protocol keyword list is unchanged.
- The tree is now fully pyflakes-clean: removed three unnecessary `global` declarations in the dashboard cache refreshers (the caches are dicts mutated in place, never rebound), a dead `fan_pct` local, and an unused `pytest` import. The CI lint step is now a hard gate instead of report-only, so any regression fails the build.

## [1.2.1] - 2026-08-26

### Added
- `pyproject.toml`: macmon is now pip-installable (`pip install .`, `pipx install .`), with a `macmon` console entry point and a machine-enforced `requires-python >= 3.11` (no more obscure `tomllib` error on 3.10).

### Fixed
- **(high)** The live dashboard's Unix key reader did not drain ANSI escape sequences, so arrow / End / Delete keys could fire action shortcuts (End -> Focus mode quit apps, Delete -> a process kill, Right-arrow -> a full clean). Both readers now drain on ESC, matching the existing Windows guard.
- Sentinel network RTT used BSD-only `ping` flags, so RTT and the network-saturation alert were dead on Linux and Windows; now branches per OS.
- Sentinel `purge` could crash the sampler on timeout (losing cooldown state and spamming alerts) and stamped its cooldown only on success; now guarded and stamped on attempt.
- `sentinel --trim` could close an actively-running AI session; it now builds idle streaks from measured CPU and never trims a busy session.
- Windows `clean` double-counted and could over-delete `%LOCALAPPDATA%\Temp`; the cache scan is scoped to `INetCache`.
- `cleaner._clean_module` reported success even when nothing was deleted; the health Docker size was parsed with binary units against docker's decimal output; the dashboard fabricated a fan RPM off-macOS; the Linux cron line did not quote paths with spaces.

### Changed
- pyflakes cleanup across the tree (54 -> 5 remaining, all intentional): dead imports removed, placeholder-less f-strings fixed. No behavior change.

## [1.2.0] - 2026-07-16

### Added
- **Cross-platform core.** The portable commands (`ps`/`kill`/`suspend`/`nice`, `disk`/`bigfiles`/`dupes`, `clean`, `gc`, `network`/`flush-dns`, `docker`, `health`, `sentinel`, `dashboard`) run on Windows and Linux; macOS-only commands degrade with a clear "requires macOS" message instead of crashing. A GitHub Actions CI matrix (macOS/Ubuntu/Windows x Python 3.11/3.13) enforces this on every push.
- Sentinel auto-remediation on memory pressure: unload idle ollama models (Level 1a), purge inactive RAM (Level 1b, macOS), and close idle AI sessions (Level 2, opt-in). The console surfaces the hidden RAM hogs -- loaded ollama models and the Docker/Colima VM footprint.
- Branded macOS notifications carry the macmon icon instead of the generic Script Editor icon.
- New sentinel levers: `--enable-auto`, `--disable-auto`, `--aggressive`, `--trim`, `--unload-ollama`, `--setup-purge`, `--test-notify`.

### Fixed
- Load average read as `0.0` forever on Windows (psutil's emulated sampler never warms up in a one-shot CLI); now falls back to a measured estimate. Caught by the new Windows CI runner.

## [1.1.0] - 2026-07-12

### Added
- **MACMON-SENTINEL**: an always-on, near-zero-cost watchdog. A single-shot sampler fires every 60s via a LaunchAgent (~0.1% average CPU, no resident process), tracks CPU/RAM/swap/load/disk/network RTT/top process/AI-agent fleet, fires native macOS notifications on thresholds, and exposes a tactical console plus manual force levers.

### Fixed / Security
- A ground-up safety audit hardened all modules (120 defects). Highlights: deletes go to the Trash and never silently escalate to permanent removal; `clean --all` no longer touches non-regenerable data (Xcode Archives, `~/.m2`, `~/.gem`); exact-match (not substring) for uninstall/startup/quarantine targets; `security --block-ip` uses a dedicated pf anchor with IP validation; safer process sweeps and honest freed-size accounting.

## [1.0.0] - 2026-03-06

### Added
- Initial public release: a terminal-native macOS system monitor and cleaner -- 30 commands including a live TUI dashboard, process manager, system cleaner, dev garbage collector, security scanner, Docker manager, disk analyzer, duplicate finder, and an autopilot daemon. 100% local, zero telemetry, MIT licensed.

[Unreleased]: https://github.com/SoCloseSociety/AegisForge/compare/v1.7.0...HEAD
[1.7.0]: https://github.com/SoCloseSociety/AegisForge/compare/v1.6.0...v1.7.0
[1.6.0]: https://github.com/SoCloseSociety/AegisForge/compare/v1.5.1...v1.6.0
[1.5.1]: https://github.com/SoCloseSociety/AegisForge/compare/v1.5.0...v1.5.1
[1.5.0]: https://github.com/SoCloseSociety/AegisForge/compare/v1.4.0...v1.5.0
[1.4.0]: https://github.com/SoCloseSociety/AegisForge/compare/v1.3.0...v1.4.0
[1.3.0]: https://github.com/SoCloseSociety/AegisForge/compare/v1.2.1...v1.3.0
[1.2.1]: https://github.com/SoCloseSociety/AegisForge/compare/v1.2.0...v1.2.1
[1.2.0]: https://github.com/SoCloseSociety/AegisForge/compare/v1.1.0...v1.2.0
[1.1.0]: https://github.com/SoCloseSociety/AegisForge/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/SoCloseSociety/AegisForge/releases/tag/v1.0.0
