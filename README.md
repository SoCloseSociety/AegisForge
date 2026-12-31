<p align="center">
  <img src="https://raw.githubusercontent.com/SoCloseSociety/.github/main/assets/org-banner.svg" alt="SoClose Society" width="900">
</p>

<h1 align="center">AegisForge -- the free, open-source Mac cleaner &amp; system monitor for developers</h1>

```bash
uvx --from git+https://github.com/SoCloseSociety/AegisForge aegis gc --scan
```

<p align="center"><em>(formerly macmon)</em> -- the line above runs it with no install (needs <a href="https://docs.astral.sh/uv/">uv</a>); the command is <code>aegis</code>.</p>

<p align="center">
  <strong>A terminal-native macOS system monitor, cleaner and optimizer -- a free, private, open-source CCleaner alternative built for developers. 100% local, zero telemetry.</strong>
</p>

<p align="center">
  <a href="https://github.com/SoCloseSociety/AegisForge/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/SoCloseSociety/AegisForge/ci.yml?branch=main&style=flat-square&label=CI" alt="CI"></a>
  <a href="https://github.com/SoCloseSociety/AegisForge/stargazers"><img src="https://img.shields.io/github/stars/SoCloseSociety/AegisForge?style=flat-square&color=575ECF" alt="Stars"></a>
  <img src="https://img.shields.io/badge/python-3.11%2B-575ECF?style=flat-square&logo=python&logoColor=white" alt="Python 3.11+">
  <img src="https://img.shields.io/badge/macOS-12%2B-575ECF?style=flat-square&logo=apple&logoColor=white" alt="macOS 12+">
  <img src="https://img.shields.io/badge/Windows%20%7C%20Linux-core-575ECF?style=flat-square" alt="Windows and Linux core support">
  <img src="https://img.shields.io/badge/license-MIT-575ECF?style=flat-square" alt="License">
  <img src="https://img.shields.io/badge/modules-40-575ECF?style=flat-square" alt="41 modules">
  <img src="https://img.shields.io/badge/commands-37-575ECF?style=flat-square" alt="37 commands">
  <img src="https://img.shields.io/badge/telemetry-none-brightgreen?style=flat-square" alt="No telemetry">
  <img src="https://img.shields.io/badge/cost-$0-brightgreen?style=flat-square" alt="Zero Cost">
</p>

<p align="center">
  <a href="#installation">Install</a> &bull;
  <a href="#quick-start">Quick Start</a> &bull;
  <a href="#screenshots">Screenshots</a> &bull;
  <a href="#sentinel-always-on-monitor">Sentinel</a> &bull;
  <a href="#features">Features</a> &bull;
  <a href="#command-reference">Commands</a> &bull;
  <a href="https://soclose.co">SoClose</a>
</p>

<p align="center">
  <img src="assets/sentinel.svg" alt="aegis sentinel -- real-time tactical system monitor for macOS" width="820">
</p>

---

## What is AegisForge?

**AegisForge** (CLI: `aegis`, formerly `macmon`) is a **free, open-source Mac system monitor and cleaner** that runs entirely in your terminal. Think **CCleaner Pro + Activity Monitor + Security Scanner + Docker Manager**, reimagined as one fast CLI with a live TUI dashboard -- purpose-built for developers who live in the shell.

If you have ever searched for *"how to clean my Mac"*, *"free CCleaner alternative for macOS"*, *"free up disk space on Mac"*, *"why is my Mac slow"*, or *"macOS system monitor CLI"* -- this is the tool, and it never phones home.

**37 commands** · **41 modules** · **Live dashboard** · **Sentinel always-on watchdog** · **Keyboard shortcuts that execute real actions** · **Autopilot daemon** · **Thermal management** · **Security &amp; malware scanner** · **Docker manager** · **100% local, zero telemetry**

### Why developers pick AegisForge

- **Free &amp; open source (MIT)** -- no license, no account, no upsell, no cloud.
- **Private by design** -- everything runs locally; nothing is uploaded, ever.
- **Developer-first cleanup** -- reclaims `node_modules`, stale venvs, Docker cache, Xcode/DerivedData, npm/pip/brew caches with safety guards.
- **Safe deletes** -- moves to Trash by default and never silently escalates to permanent deletion.
- **One binary of a habit** -- monitor, clean, secure and keep your Mac fast from a single CLI.

---

## Platform support

AegisForge is **macOS-first** (that is where every feature works), with a
**cross-platform core** so the portable tools also run on Windows and Linux.
On other platforms, macOS-only commands degrade gracefully with a clear
"requires macOS" message instead of crashing.

This is not a claim -- it is enforced. [CI](.github/workflows/ci.yml) runs on
**macOS, Ubuntu and Windows** (Python 3.11 and 3.13) on every push: it imports
every module, smoke-tests the portable commands, and asserts that every
macOS-only command exits cleanly with a "requires macOS" notice off-mac.

| Feature | macOS | Windows | Linux |
|---|:---:|:---:|:---:|
| `ps` / `kill` / `suspend` / `nice` (processes) | ✅ | ✅ | ✅ |
| `checkup` / `memory` | ✅ | ✅ | ✅ |
| `disk` / `bigfiles` / `dupes` | ✅ | ✅ | ✅ |
| `clean` (temp / cache / logs / dev caches) <sup>1</sup> | ✅ | ✅ | ✅ |
| `gc` (node_modules, venvs, docker, caches) <sup>2</sup> | ✅ | ✅ | ✅ |
| `network` / `flush-dns` | ✅ | ✅ | ✅ |
| `docker` management | ✅ | ✅ | ✅ |
| `health` score | ✅ | ✅ (core checks, pending restart, drive health, all fixed drives) | ✅ (core checks) |
| **`sentinel`** monitor + auto-remediation | ✅ | ✅ (Task Scheduler) | ✅ (systemd --user timer, cron fallback) |
| **`guard`** safe autonomous remediation <sup>3</sup> | opt-in | opt-in | ✅ (automatic) |
| Live `dashboard` (TUI) | ✅ | ✅ | ✅ |
| `security` (pf, SIP, FileVault, Gatekeeper) | ✅ | -- | -- |
| `security` (nftables/ufw, listening ports, SSH, AppArmor, updates, LUKS, failed logins, sudoers, PATH, Secure Boot, fail2ban) <sup>4</sup> | -- | -- | ✅ |
| `security` (Defender or the active antivirus, firewall profiles, BitLocker, UAC, Windows Update + pending restart, Remote Desktop, SMBv1, listening ports, Secure Boot, startup items) <sup>5</sup> | -- | ✅ | -- |
| `startup` (systemd units + XDG autostart) / `uninstall` (apt, flatpak, pipx, pip --user) / `auto` | ✅ | -- | ✅ |
| `startup` (Run keys, startup folders, scheduled tasks) / `uninstall` (installed programs, vendor uninstaller) / `auto` <sup>5</sup> | -- | ✅ | -- |
| `privacy` | ✅ | ✅ | ✅ |
| `focus` | ✅ | -- | -- |

<sup>1</sup> Core paths only (temp, caches, logs, dev caches) route through the
cross-platform layer. `clean --browsers` uses macOS browser-profile paths, so it finds
nothing on Linux today. On Windows it empties the caches of closed browsers only (Chrome,
Edge, Brave, Vivaldi, Chromium, Opera, Firefox), never cookies or logins; crash dumps are
cleaned too. Everything goes to the Recycle Bin, and a file on a network or removable
drive, which has none, is skipped instead of being deleted for good.

<sup>2</sup> Core scanning (node_modules, venvs, `__pycache__`, Docker, npm /
pnpm / yarn / bun) is cross-platform, and the pip cache is resolved per OS
(`~/Library/Caches/pip`, `%LOCALAPPDATA%\pip\Cache`, `$XDG_CACHE_HOME/pip`).

<sup>3</sup> `aegis guard`: only processes on an allow-list (background indexers and
thumbnailers by default) are ever touched; interactive apps, the desktop session,
shells, system services, containers, the VPN and local LLM runtimes are protected by
name, command line and systemd unit. The ladder is renice, then pause (always
resumed after 5 min), then terminate only if `guard_allow_kill` is set. A renice
happens only when this user could restore the old priority afterwards (root, or a
Linux RLIMIT_NICE that allows it; a stock desktop user cannot, so the guard goes
straight to the pause). A pause is written to disk (atomic, locked) before the
SIGSTOP, a systemd --user timer resumes it even if the sampler never runs again,
and every sample resumes a stopped allow-listed process that has no pause record.
On Linux it is automatic (`guard_mode` `act`; `dry-run` and `off` exist).
In `act` mode every step is logged as a dry-run on an earlier sample first, at most
6 actions an hour. `aegis guard --undo` (and `aegis sentinel --pause` / `--uninstall`,
which undo first) reverts every change it can and reports, and keeps, any it cannot.

<sup>4</sup> Read-only by default; as a normal user the checks that need root say
so (N/A) instead of guessing. `--apply` (root) only runs the low-risk fixes
(unattended upgrades, `chmod o-w` on PATH directories, sudoers file modes):
SSH and firewall changes are never automatic.

<sup>5</sup> Read-only: on Windows `aegis security` never changes a setting. A check that
cannot be read shows as N/A and is left out of the score. `startup --disable` sets the same
per-user flag as Task Manager (`--enable` puts it back); machine-wide items and scheduled
tasks are listed, never changed. `uninstall` always asks before it starts the vendor's own
uninstaller, even with `--yes`, and only lists leftover data folders.

On Windows/Linux install with `uvx` / `pipx` / `pip` (see [Installation](#installation)),
or clone + `pip install -r requirements.txt` and run `python macmon.py` (the
entry script keeps its historical name). The `install.sh` script sets up the
`aegis` command on macOS/Linux.

---

## Screenshots

<table>
<tr>
<td width="50%" valign="top" align="center">
<strong>System health, scored /100</strong><br>
<img src="assets/health.svg" alt="aegis health -- macOS system health check with a score out of 100" width="100%">
</td>
<td width="50%" valign="top" align="center">
<strong>One-pass junk &amp; cache cleaner</strong><br>
<img src="assets/clean.svg" alt="aegis clean -- free up disk space on macOS by clearing caches, logs and temp files" width="100%">
</td>
</tr>
<tr>
<td width="50%" valign="top" align="center">
<strong>Security &amp; malware audit</strong><br>
<img src="assets/security.svg" alt="aegis security -- macOS network security, firewall and malware indicator scan" width="100%">
</td>
<td width="50%" valign="top" align="center">
<strong>Categorized process monitor</strong><br>
<img src="assets/ps.svg" alt="aegis ps -- developer process monitor for macOS grouped by category" width="100%">
</td>
</tr>
</table>

> Above: the **Sentinel** tactical console (top of page). All output is real, rendered live -- no mockups.

---

## Features

<table>
<tr>
<td width="50%" valign="top">

### Live Dashboard
Full-screen TUI with real-time monitoring:
- CPU per-core with sparkline history
- RAM / Swap / Wired / Active breakdown
- Disk I/O rates & Network sparklines
- Thermal monitoring (CPU temp, fan RPM, throttle detection)
- Security score & Docker containers live panels
- Process list with category icons
- Alerts & smart suggestions

</td>
<td width="50%" valign="top">

### Interactive Keyboard Shortcuts
Execute **real actions** directly from the dashboard:

| Key | Action |
|-----|--------|
| `S` | Sweep: kill zombies, orphans, stale locks |
| `P` | Purge inactive RAM |
| `C` | Full system clean (junk, caches, browsers) |
| `G` | Dev garbage collector (node_modules, venvs) |
| `H` | Health check + auto-fix |
| `K` | Full security audit |
| `D` | Docker overview |
| `F` | Focus mode (quit apps, DND) |
| `1-9` | Kill process #N from the list |
| `Q` | Quit |

</td>
</tr>
</table>

<table>
<tr>
<td width="33%" valign="top">

### System Cleaner
- System junk (temp, logs, crash reports)
- 8 browsers (Chrome, Safari, Firefox, Arc, Brave, Opera, Edge, Chromium)
- App caches (Xcode, VSCode, Cursor, Slack, Spotify, JetBrains...)
- Clipboard & recent items clear
- Schedule via launchd

</td>
<td width="33%" valign="top">

### Dev Garbage Collector
- npm / pnpm / yarn / bun caches
- Stale `node_modules` and `venvs`
- `__pycache__`, `.DS_Store`
- Homebrew, Docker, Xcode DerivedData
- iOS Simulators, Go, Cargo

</td>
<td width="33%" valign="top">

### Security Scanner
- Security score /100
- Firewall, SIP, Gatekeeper, FileVault
- Suspicious port detection (Metasploit, IRC, backdoors)
- Remote tool detection (TeamViewer, AnyDesk, VNC)
- Malware indicators & crypto miners
- IP blocking via pf & process quarantine

</td>
</tr>
<tr>
<td width="33%" valign="top">

### Process Manager
- Category detection (IDE, browser, Docker, Node, Python...)
- Kill / suspend / resume / renice / quit / restart
- Zombie & orphan sweep
- Port manager with lsof fallback

</td>
<td width="33%" valign="top">

### Docker Manager
- Container / image / volume / network listing
- Full prune, stop-all, restart, logs, live stats
- Compose project listing
- Security scan (privileged, host network, root, public ports)

</td>
<td width="33%" valign="top">

### Autopilot Daemon
Background rules engine:
- RAM critical → purge
- CPU runaway → renice
- Thermal management → auto-throttle
- Security monitoring → alerts
- Browser RAM hog → notification
- Low disk & weekly clean reminders

</td>
</tr>
<tr>
<td width="33%" valign="top">

### Privacy Cleaner
- Recent items, Finder, QuickLook cache
- Shell history (zsh/bash/fish)
- REPL history (Python/Node/SQLite/IRB)
- Spotlight, SSH known_hosts, Siri

</td>
<td width="33%" valign="top">

### Health Check
- 13+ system checks with score /100
- Auto-fix for safe issues
- Report saving & history

</td>
<td width="33%" valign="top">

### More Tools
- **Startup Manager** -- LaunchAgents, daemons, cron
- **App Uninstaller** -- full leftover detection
- **Duplicate Finder** -- 3-phase xxhash + SHA-256
- **Disk Analyzer** -- big files, categorization
- **Focus Mode** -- quit apps, DND, restore

</td>
</tr>
</table>

---

## Installation

### Option 0 -- no install (uvx)

Run any command straight from GitHub in a throwaway environment
([uv](https://docs.astral.sh/uv/) required):

```bash
uvx --from git+https://github.com/SoCloseSociety/AegisForge aegis gc --scan
uvx --from git+https://github.com/SoCloseSociety/AegisForge aegis health
```

Keep it around with `uv tool install git+https://github.com/SoCloseSociety/AegisForge`.

### Option 1 -- install script (recommended)

```bash
git clone https://github.com/SoCloseSociety/AegisForge.git
cd AegisForge
bash install.sh
```

This will:
1. Check Python 3.11+
2. Create a venv at `~/.macmon/venv`
3. Install dependencies (`rich`, `psutil`, `typer`, `send2trash`, `xxhash`)
4. Create the `/usr/local/bin/aegis` wrapper (plus `/usr/local/bin/macmon`, the deprecated alias)
5. Initialize config at `~/.macmon/config.toml`

### Option 2 -- pip

AegisForge is a standard Python package (`pyproject.toml`), so it installs with
pip into any Python 3.11+ environment and puts the `aegis` command on your PATH:

```bash
git clone https://github.com/SoCloseSociety/AegisForge.git
cd AegisForge
pip install .
```

Prefer an isolated install? [`pipx`](https://pipx.pypa.io) works out of the box:

```bash
pipx install .
```

For development, use an editable install: `pip install -e .`

PyPI release planned: `pip install aegisforge` will install the same `aegis`
command once published.

### Renamed from macmon

The project was called **macmon** until 1.6.x. The command is now `aegis`;
`macmon` is still installed as an alias for at least one release (same
commands, same output, plus a one-line rename notice on an interactive
terminal). Nothing else moves: state and config stay in `~/.macmon/`, the
Sentinel LaunchAgent keeps its label, and the Python package stays
`macmon_core`. Old GitHub URLs (`SoCloseSociety/macmon`) redirect here.

### Build DMG (optional)

```bash
bash build_dmg.sh
open dist/macmon.dmg
```

---

## Quick Start

```bash
# Launch the live dashboard
aegis

# Full system clean
aegis clean --all -y

# Dev garbage collector
aegis gc --all -y

# Security audit
aegis security

# Health check + auto-fix
aegis health --fix

# Kill zombies & orphans
aegis sweep -y

# Purge RAM
aegis purge

# Start autopilot daemon
aegis auto --start

# Focus mode
aegis focus

# All commands
aegis --help
```

---

## Command Reference

| Command | Description |
|---------|-------------|
| `aegis` | Live dashboard |
| `aegis ps` | Process list with categories |
| `aegis kill <target>` | Kill process |
| `aegis suspend / resume <target>` | Suspend / resume process |
| `aegis nice <target> <val>` | Renice process |
| `aegis quit / restart <app>` | Graceful quit / restart app |
| `aegis sweep` | Kill zombies, orphans, stale locks |
| `aegis ports` | Port manager |
| `aegis clean --scan` | Preview cleanable junk |
| `aegis clean --all -y` | Full system clean |
| `aegis clean --system` | Linux: package archives, old journals and crash dumps (administrator) |
| `aegis clean --browsers` | Browser cleaner |
| `aegis gc --scan` | Preview dev garbage |
| `aegis gc --all -y` | Full dev GC, except what is asked one by one: virtual environments and everything Docker |
| `aegis privacy --scan` | Preview privacy traces |
| `aegis privacy --full -y` | Wipe all traces |
| `aegis health` | Health check /100 |
| `aegis health --fix` | Auto-fix safe issues |
| `aegis startup --list` | List startup items |
| `aegis startup --audit` | Audit suspicious items |
| `aegis uninstall <app>` | Uninstall + leftover cleanup |
| `aegis dupes <path>` | Find duplicate files |
| `aegis checkup` | One look at everything: security, health, space to recover, memory, startup. Changes nothing |
| `aegis memory` | Who holds the memory, by application, and what looks forgotten |
| `aegis bigfiles` | Find large files |
| `aegis disk` | Disk usage analyzer |
| `aegis network` | Network connections |
| `aegis flush-dns` | Flush DNS cache |
| `aegis security` | Security audit /100 |
| `aegis security --block-ip <ip>` | Block IP via pf firewall |
| `aegis security --quarantine <proc>` | Kill + block process |
| `aegis phone` | Android phone: battery and settings, as a plan (changes nothing) |
| `aegis phone --apply` | Apply the recommended settings, each one re-read (`--undo` puts them back) |
| `aegis pressure --install` | Heavy background work gives way to your apps and waits when memory runs out, now and at every login (`--uninstall` stops it) |
| `aegis relief` | Give memory back: close the Gradle and Kotlin build servers nobody uses (`--scan` only says which, `--install` runs it every two minutes on Linux and Windows) |
| `aegis docker` | Docker overview |
| `aegis docker --prune` | Docker cleanup, each step asked for (even with `-y`) |
| `aegis docker --scan` | Docker security audit |
| `aegis auto --start / --stop` | Start / stop autopilot daemon |
| `aegis focus / restore` | Focus mode on / off |
| `aegis purge` | Purge inactive RAM |
| `aegis report` | Session report |
| `aegis config --show / --edit` | View / edit config |
| `aegis sentinel --install` | Arm the always-on light monitor |
| `aegis sentinel` | Tactical console snapshot |
| `aegis sentinel --watch` | Live tactical console |
| `aegis sentinel --force-clean` | Manual override: scan then clean |
| `aegis sentinel --test-notify` | Test notification (shows the AegisForge icon) |
| `aegis sentinel --enable-auto` | Enable safe auto-remediation (unload idle ollama models + RAM purge) |
| `aegis sentinel --enable-auto --aggressive` | Also auto-close idle AI sessions |
| `aegis sentinel --enable-auto --reap` | Also auto-reap PROVEN leaked orphans (PID 1 + parent watched dying) |
| `aegis sentinel --disable-auto` | Disable all auto-remediation (back to notify-only) |
| `aegis sentinel --trim` | Close idle AI sessions now |
| `aegis sentinel --reap-orphans` | List proven leaked orphans and reap them now (asks first) |
| `aegis sentinel --unload-ollama` | Unload idle ollama models now (they reload on demand) |
| `aegis sentinel --setup-purge` | Grant passwordless `purge` via sudoers so auto-purge runs unattended |

---

## Sentinel (always-on monitor)

An ultra-light watchdog that keeps the Mac operational without you watching it.

- **Near-zero cost:** a single-shot sampler fires every 60s via a LaunchAgent,
  measures in ~0.5s, appends one compact JSON line, then exits. No resident
  process between samples (~0.1% average CPU, ~20 MB peak per sample).
- **Precise:** tracks CPU, RAM, swap, load, disk, network RTT, the top CPU
  process, and the AI-agent fleet (Claude Code / codex / MCP counts + RSS) so
  forgotten sessions are surfaced, not rediscovered in a crisis.
- **Hidden RAM hogs, surfaced:** it also tracks the two big ones nothing else
  shows you -- **loaded ollama models** (`ollama ps`, multi-GB and easy to
  forget) and the **Docker/Colima VM footprint**. The VM is *notify-only*: the
  Sentinel warns above `vm_gb` and never stops it on its own.
- **Auto-interaction:** threshold alerts fire native macOS notifications
  (swap high, memory pressure, runaway process, network saturated, low disk,
  AI fleet too large), each with a cooldown.
- **Auto-remediation (safe escalation):** nothing is automatic until you opt in.
  Remediation only fires when memory pressure is genuinely critical (RAM above
  `ram_critical` **and** swap above `swap_critical_gb`), and the Sentinel always
  notifies what it did:
  - **Level 1a -- `auto_unload_ollama`** (non-destructive): unloads **idle**
    ollama models when RAM is critical and they hold at least `ollama_gb`. Never
    touches a model mid-inference (a busy runner is detected and skipped), and
    models reload automatically on the next request. **Turned ON by
    `--enable-auto`.**
  - **Level 1b -- `auto_purge`** (non-destructive, macOS only): frees inactive
    RAM via `purge`. **Turned ON by `--enable-auto`.**
  - **Level 2 -- `auto_trim_fleet`** (opt-in): closes *idle* AI coding sessions
    (Claude Code) beyond a configurable minimum (`fleet_keep`), protecting the
    most recently active ones so the session you are using is never touched. A
    session must be idle for `idle_samples` samples (~10 min) first, and sessions
    are resumable (`--resume`). **Requires `aegis sentinel --enable-auto --aggressive`.**
  - Turn everything back off with `aegis sentinel --disable-auto` (notify-only).
  - Manual levers any time: `aegis sentinel --trim` closes idle sessions now,
    `aegis sentinel --unload-ollama` unloads idle ollama models now.

> **Heads-up:** `--enable-auto` enables levels 1a **and** 1b. That means once RAM
> is critical, the Sentinel may unload your loaded ollama models without asking. It is
> non-destructive (they reload on demand, and never mid-inference), but if you
> want notifications only, do not run `--enable-auto`.

### Passwordless purge (`--setup-purge`)

`purge` requires root, so unattended `auto_purge` needs sudo without a password
prompt. `aegis sentinel --setup-purge` sets that up explicitly, and only that:

- It writes **`/etc/sudoers.d/macmon-purge`** containing exactly one line:
  `<your-user> ALL=(root) NOPASSWD: /usr/sbin/purge`
- The snippet is validated with `visudo -c` **before** being installed (a
  malformed sudoers file would break `sudo` system-wide), then installed `0440`.
- The grant is **scoped to that single binary** -- `/usr/sbin/purge` and nothing
  else. It is not blanket passwordless sudo.
- Without it, `auto_purge` is simply skipped and notifications still fire. It is
  optional.
- **Revoke at any time:** `sudo rm /etc/sudoers.d/macmon-purge`
- **Manual override:** force levers when you must push the system --
  `--force-purge`, `--force-clean`, `--force-focus`, `--pause` / `--resume`.
- **Branded notifications:** alerts pop up as **AegisForge** carrying its icon
  (not the generic Script Editor icon) via a tiny bundled notifier app. Try it
  with `aegis sentinel --test-notify`.

```bash
aegis sentinel --install     # arm it (LaunchAgent, 60s sampler)
aegis sentinel               # tactical snapshot with gauges + sparklines + FORGE panel
aegis sentinel --watch       # live console
aegis sentinel --status      # agent + config status
aegis sentinel --log         # recent alerts
```

### AegisForge -- the proactive layer

**AegisForge** ("fleet health, forged") is the product and what you see:
the console theme and banner, the notification identity, and a set of
*anticipatory* detectors (`macmon_core/aegis.py`) that read the metrics
history so the sentinel alerts on **trajectory**, not just on the current
value.

All detectors are **on by default and notify-only**:

| Detector | Fires when | Example notification |
|---|---|---|
| Swap climbing | swap >= `swap_trend_min_gb`, rising >= `swap_slope_gb_min` GB/min, and due to cross `swap_critical_gb` within `swap_eta_min` (before the line -- past it, the absolute alert owns it) | `Swap 5.7 GB, climbing +0.30 GB/min -- reaches the 8 GB critical line in ~8 min at this rate. Biggest RSS: ...` |
| Memory pressure climbing | same contract on RAM% (`ram_trend_min`, `ram_slope_pct_min`, `ram_eta_min` -> `ram_critical`) | `RAM 84%, climbing +1.5%/min -- hits the 90% critical line in ~4 min` |
| Load catastrophe | load1 > `load_factor` x logical cores for `load_sustain` consecutive samples | `Load 32.0 on 12 cores (2.7x) for 3 samples -- top CPU: node 41%, ...` (CPU% is a share of the whole machine: per-process % divided by logical cores, so 100 = every core busy) |
| Process swarm | headless browsers (puppeteer / playwright / Chrome for Testing / any browser binary run `--headless`) grow by `swarm_headless_growth` within `swarm_window` samples or exceed `swarm_headless_max`; any other executable grows by `swarm_growth` while >= `swarm_min` | `59 headless browser processes (+35 in 5 min), spawned by node shoot.mjs (pid 4242). Not auto-killed (live workload)` |
| Leaked orphans | >= `orphan_alert_min` dev processes (headless browsers, node incl. next-server, python) sit under PID 1 **and** their parent is proven dead | `3 leaked dev processes (parent exited, reparented to PID 1, +3 over the window): Google Chrome for Testing x3` |

The console's **FORGE** panel shows the same figures live (slope, ETA,
sustained load, swarm growth and its spawner, proven vs. unproven orphans).

**What "proven dead" means -- and the safety line.** The only auto-action
AegisForge can take is reaping leaked orphans, and it is **opt-in**
(`auto_reap_orphans`, off by default; `--enable-auto --reap`, or on demand with
`--reap-orphans`). A process qualifies only if **all** of these hold:

- it is reparented to PID 1 **and** an earlier sample saw it under a live parent
  that a later sample saw exit (or turn zombie, or have its PID reused). A dead
  process-*group* leader is deliberately not accepted as proof: on macOS every
  launchd/brew-services job and the Android emulator look like that;
- it is in a dev family (headless browser, node, python) and outside the
  never-touch set -- IDEs and their helpers, Claude/codex/MCP sessions and native
  hosts, `~/.claude` `~/.codex` `~/.cursor` `~/.vscode` infrastructure, ollama and
  local LLM runtimes, Sentinel/NeoBot/fleet processes (WireGuard, sshd), VMs and
  containers, terminals and shells, other users, anything under `/System`,
  `/usr/libexec`, `/usr/sbin`, and your apps under `/Applications` (except a
  browser binary running `--headless`, which is an automation instance);
- it has been idle (< 1% CPU, itself and its descendants) for `reap_idle_samples`
  samples, holds no live socket -- no ESTABLISHED connection, and for node/python
  no LISTEN or bound unix socket either, since an idle backgrounded dev server is
  still in service (unknown => skip) -- and is still under PID 1 at signal time.

Then, and only then, it gets **SIGTERM** (never SIGKILL). A process with a live
parent is never signalled, whatever the swarm looks like: the swarm detector
names the spawner and leaves stopping it to you.

### Native desktop app (AegisForge.app -- macOS + Windows)

Prefer a real app window to the terminal? `AegisForge.app` is a real
window (Dock icon, no browser) showing the app page in the system's own web view,
the same page on every system, in French or English -- wrapping the same engine,
with a sidebar of seven sections and a top bar of live vitals plus a global
worst-severity indicator:

| Section | What it shows | What it can do (each a confirmed funnel) |
| --- | --- | --- |
| Overview | CPU / RAM / swap / load / disk bars + sparklines, FORGE anticipation lines, health score, recent alerts | -- |
| Processes | top processes, search + sort, `PROTECTED` rows | Kill (SIGTERM) / Suspend / Resume per row, Purge RAM |
| Clean | Scan -> itemized Review (checkboxes, sizes) -> Confirm -> Done "freed X" | Trash-first clean of the ticked categories only |
| Security | scored scan, pass / warn / fail findings + fix hints | quarantine a process |
| Docker | overview stats, containers / images / volumes / disk usage | prune dangling images (never `-a`, never volumes) |
| Disk | top-level usage bars, big files | Reveal in Finder |
| Sentinel | sampler state, FORGE trends, the detectors, thresholds | Pause / Resume, the four opt-in auto-remediation switches (default OFF) |

Reads come from a local server that only reads (127.0.0.1, GET only). **Actions go through `app_api.Api`
in-process** -- the one guarded entry point -- and only from a funnel's confirm
step; reads are the same pure dict builders the CLI shares. Every guardrail
holds: protected processes are refused, a guarded one (IDE, agent, LLM,
container, the fleet, the app's own render process ...) needs an explicit
acknowledgement, cleaning is preview-first and Trash-first, the docker prune is
dangling-only, only the four opt-in keys flip, nothing auto-runs on construction
or a timer. It does not sample on its own -- it reads what the 60s LaunchAgent
sampler wrote. If pywebview is absent the entry point falls back to the Qt
window, then the menu-bar agent, so nothing regresses. **Full Disk Access** is
still needed to analyze/clean macOS-protected folders (as for any Mac disk tool).

The page is built on one design system (`assets/webui/app.css`): the AegisForge
brand tokens (ground / mint / ember, the same `C[]` palette the Rich console
uses) behind a semantic layer, dark by default with a coherent light ramp
(follows the system, or Auto / Dark / Light from the sidebar), skeleton / empty
/ error / stale states, keyboard navigation (1-7 jump to a section), a
phone-width layout with a bottom tab bar, and no font, image or script from the
network. Build it (only needed for the app; the CLI never depends on it):

```bash
pip install -e ".[app]"     # pywebview + rumps + pyobjc, app-only
./build_aegisforge.sh       # -> dist/AegisForge.app   (add --dmg for a disk image)
open dist/AegisForge.app
```

It builds like the fleet's Sentinel.app: PyInstaller `--windowed`, the
ember-shield icon, ad-hoc codesigned, a real windowed app (Dock icon); the page
lives in `assets/webui/` (bundled). If pywebview is absent it degrades to a
menu-bar agent that opens the dashboard in the browser. It is a convenience
shell -- every safety guarantee above still comes from the one engine.

**Full Disk Access.** Like every macOS disk tool, the app needs Full Disk Access
to analyze or clean folders macOS protects (Documents, Desktop, Downloads, and
`~/Library` corners): grant it under *System Settings > Privacy & Security > Full
Disk Access*. Without it, a **Disk** analysis of a protected folder blocks on the
macOS TCC gate (the CLI, run from a terminal that already has access, is
unaffected); accessible paths like `/usr/local` or `/Applications` work either way.

### Sentinel config

Config lives in `~/.macmon/sentinel.conf` (JSON). Any key you omit falls back to
the default below.

| Key | Default | Meaning |
|---|---|---|
| `swap_used_gb` | `6.0` | Alert when swap usage exceeds this many GB |
| `ram_pct` | `92.0` | Alert when RAM usage exceeds this percentage |
| `proc_cpu` | `95.0` | Alert when a single process exceeds this share of the whole machine's CPU (per-process % divided by logical cores: 100 = every core busy), i.e. a runaway |
| `rtt_ms` | `400.0` | Alert when network round-trip time exceeds this |
| `disk_free_gb` | `15.0` | Alert when free disk space drops below this |
| `ai_fleet` | `12` | Alert when the AI-agent fleet exceeds this many processes |
| `ping_every` | `5` | Ping only every Nth sample (spares a metered link) |
| `ollama_gb` | `2.0` | Warn when idle ollama models hold more than this |
| `vm_gb` | `4.0` | Warn when a Docker/Colima VM holds more than this (notify-only) |
| `auto_purge` | `false` | Level 1b: purge inactive RAM when critical (macOS only) |
| `auto_unload_ollama` | `false` | Level 1a: unload idle ollama models when critical |
| `auto_trim_fleet` | `false` | Level 2: close idle AI sessions when critical |
| `fleet_keep` | `4` | Always keep at least this many AI sessions alive |
| `ram_critical` | `90.0` | Remediation triggers above this RAM% ... |
| `swap_critical_gb` | `8.0` | ... **and** above this swap usage, never on one alone |
| `idle_samples` | `10` | A session must be idle this many samples (~10 min) before trimming |
| `trend_window` | `10` | Samples used for slope / ETA (~10 min) |
| `swap_trend_min_gb` / `swap_slope_gb_min` / `swap_eta_min` | `3.0` / `0.1` / `20` | Swap-climbing alert: floor (GB), slope (GB/min), ETA to `swap_critical_gb` (min) |
| `ram_trend_min` / `ram_slope_pct_min` / `ram_eta_min` | `75` / `1.0` / `15` | Memory-climbing alert: floor (%), slope (%/min), ETA to `ram_critical` (min) |
| `load_factor` / `load_sustain` | `2.0` / `3` | Load catastrophe: load1 > factor x cores, for this many consecutive samples |
| `swarm_window` | `5` | Growth is measured against the sample this many samples back |
| `swarm_headless_min` / `swarm_headless_growth` / `swarm_headless_max` | `8` / `8` / `40` | Headless-browser swarm: floor, growth in the window, absolute cap |
| `swarm_floor` / `swarm_min` / `swarm_growth` | `8` / `24` / `12` | Any executable: tracked from `swarm_floor` instances; alert at >= `swarm_min` with >= `swarm_growth` growth |
| `orphan_alert_min` | `3` | Alert when this many PROVEN leaked orphans are present |
| `auto_reap_orphans` | `false` | Opt-in: SIGTERM proven leaked orphans (see the safety line above) |
| `reap_idle_samples` | `5` | A leak must be idle this many samples (~5 min) before reaping |
| `reap_families` | `["headless","node","python"]` | Which leak families may be reaped |
| `reap_max` | `40` | At most this many reaps per cycle |

---

## Architecture

```
macmon.py                CLI router (typer, 37 commands; the `aegis` command, historical file name)
macmon_core/
  dashboard.py           Live TUI (rich) -- 12 panels, keyboard shortcuts
  sentinel.py            Sentinel: 60s sampler, alerts, auto-remediation
  aegis.py               AegisForge layer: theme/brand, trend detectors, lineage-proven leak reaper
  app_menubar.py         AegisForge.app menu-bar face (rumps, optional): reads the sampler's rows, explicit actions only
  app_webui.py           AegisForge.app reads: loopback server (127.0.0.1, GET only) + the native window
  app_api.py             AegisForge.app actions: the pywebview js_api bridge (every guardrail enforced here)
assets/webui/            the app page (index.html, app.css = the design system, app.js, mark.svg) -- offline, no HTML-string sink
  processes.py           Process manager, sweep, ports
  cleaner.py             System cleaner (junk, browsers, apps)
  gc.py                  Dev garbage collector
  security.py            Security scanner & IP blocking
  docker_mgr.py          Docker container/image/volume management
  autopilot.py           Daemon, thermal rules, security rules, focus mode
  health.py              Health check /100 & reports
  privacy.py             Privacy traces wiper
  startup.py             Startup/login items manager
  uninstaller.py         App uninstaller with leftover detection
  duplicates.py          Duplicate file finder (xxhash + SHA-256)
  disk.py                Disk analyzer & big file finder
  network.py             Network monitor
  config.py              TOML config manager
  windows_security.py    Windows security audit (registry first, PowerShell with a timeout)
  windows_system.py      Windows startup items, installed programs, health rows, cache folders
  platform_compat.py     Cross-platform layer (macOS / Windows / Linux paths, require_os)
  utils.py               Shared utilities, SQLite DB, logging
```

## Tech Stack

<p>
  <img src="https://img.shields.io/badge/Python-575ECF?style=flat-square&logo=python&logoColor=white" alt="Python">
  <img src="https://img.shields.io/badge/Rich_TUI-575ECF?style=flat-square&logo=gnometerminal&logoColor=white" alt="Rich">
  <img src="https://img.shields.io/badge/Typer_CLI-575ECF?style=flat-square&logo=gnometerminal&logoColor=white" alt="Typer">
  <img src="https://img.shields.io/badge/psutil-575ECF?style=flat-square&logo=python&logoColor=white" alt="psutil">
  <img src="https://img.shields.io/badge/SQLite-575ECF?style=flat-square&logo=sqlite&logoColor=white" alt="SQLite">
  <img src="https://img.shields.io/badge/macOS_native-575ECF?style=flat-square&logo=apple&logoColor=white" alt="macOS">
</p>

## Config

Config lives at `~/.macmon/config.toml`:

```bash
aegis config --edit
```

Key sections: `dashboard`, `thresholds`, `cleaner`, `privacy`, `gc`, `focus_mode`, `notifications`, `autopilot`.

## Development

```bash
git clone https://github.com/SoCloseSociety/AegisForge
cd AegisForge
pip install -e ".[test]"   # runtime deps + pytest
pytest -q                  # 781 hermetic tests: no network, no live subprocess
```

The suite is hermetic (tmp_path + monkeypatch only), so it runs anywhere. CI
([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) runs it plus smoke
tests on macOS, Ubuntu and Windows (Python 3.11 and 3.13) on every push --
that matrix is what enforces the cross-platform behavior. Version history is in
[CHANGELOG.md](CHANGELOG.md).

## License

MIT -- see [LICENSE](LICENSE). Free forever, for any use.

## FAQ

**Is AegisForge really free?** Yes -- MIT licensed, no account, no telemetry, no paid tier.

**Does it send my data anywhere?** No. Everything runs locally on your Mac. There is zero network telemetry.

**Is it a CCleaner alternative for Mac?** Yes -- it covers the same ground (caches, logs, temp, browser data, privacy traces) plus developer-specific cleanup (`node_modules`, venvs, Docker, Xcode) and safe Trash-first deletes.

**Will it delete something important?** Deletes move to the Trash by default and never silently escalate to permanent removal. Destructive categories are opt-in.

**Which macOS versions?** macOS 12 (Monterey) and newer, on Apple Silicon and Intel. Python 3.11+.

---

<sub><strong>Keywords:</strong> mac cleaner · macOS system monitor · clean my Mac · free CCleaner alternative macOS · free up disk space Mac · why is my Mac slow · macOS terminal system cleaner · developer Mac tools · node_modules cleaner · Docker disk cleanup Mac · macOS privacy cleaner · macOS malware scanner CLI · Activity Monitor alternative · Mac optimizer open source · Python Typer Rich TUI · zero telemetry mac utility</sub>

---

<p align="center">
  <sub>Built with purpose by <strong><a href="https://soclose.co">SoClose</a></strong> -- Digital Innovation Through Automation & AI</sub>
</p>
