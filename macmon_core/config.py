"""Config manager for macmon."""

import subprocess

from rich.panel import Panel

from .utils import CONFIG_PATH, console, ensure_dirs, log_action

try:
    import tomllib
except ImportError as e:
    raise ImportError("AegisForge (aegis) requires Python 3.11+ (tomllib not available)") from e

DEFAULT_CONFIG = """\
# macmon configuration
# ~/.macmon/config.toml

[dashboard]
refresh_seconds = 2
max_processes = 20

[thresholds]
cpu_warn = 70
cpu_critical = 90
ram_warn = 70
ram_critical = 88
disk_warn_gb = 15
disk_critical_gb = 5

[cleaner]
log_max_age_days = 7
stale_project_days = 14
safe_delete = true

[privacy]
shell_history_keep_lines = 0

[gc]
node_modules_stale_days = 14
venv_stale_days = 14
docker_image_stale_days = 30

[focus_mode]
essential_apps = ["code", "claude", "kitty", "iterm2", "terminal", "wezterm", "alacritty"]
kill_on_focus = ["spotify", "slack", "discord", "zoom", "teams", "messages", "mail"]

[dev_ports]
watch = [3000, 3001, 4000, 5000, 5173, 8000, 8080, 8888, 9000, 9229]

[notifications]
style = "osascript"

[autopilot]
enabled = true
interval_seconds = 30
"""


def load_config() -> dict:
    ensure_dirs()
    if not CONFIG_PATH.exists():
        init_config()
    try:
        with open(CONFIG_PATH, "rb") as f:
            return tomllib.load(f)
    except Exception as e:
        console.print(f"[yellow]Warning: Could not parse config: {e}[/yellow]")
        return _defaults()


def _defaults() -> dict:
    return {
        "dashboard": {"refresh_seconds": 2, "max_processes": 20},
        "thresholds": {
            "cpu_warn": 70, "cpu_critical": 90,
            "ram_warn": 70, "ram_critical": 88,
            "disk_warn_gb": 15, "disk_critical_gb": 5,
        },
        "cleaner": {"log_max_age_days": 7, "stale_project_days": 14, "safe_delete": True},
        "privacy": {"shell_history_keep_lines": 0},
        "gc": {"node_modules_stale_days": 14, "venv_stale_days": 14, "docker_image_stale_days": 30,
               "project_dirs": []},
        "focus_mode": {
            "essential_apps": ["code", "claude", "kitty", "iterm2", "terminal"],
            "kill_on_focus": ["spotify", "slack", "discord", "zoom", "teams"],
        },
        "dev_ports": {"watch": [3000, 3001, 4000, 5000, 5173, 8000, 8080, 8888, 9000, 9229]},
        "notifications": {"style": "osascript"},
        "autopilot": {"enabled": True, "interval_seconds": 30},
    }


def init_config():
    ensure_dirs()
    if CONFIG_PATH.exists():
        console.print(f"[yellow]Config already exists at {CONFIG_PATH}[/yellow]")
        return
    CONFIG_PATH.write_text(DEFAULT_CONFIG, encoding="utf-8")
    console.print(f"[green]Created default config at {CONFIG_PATH}[/green]")
    log_action("config_init", str(CONFIG_PATH))


def show_config():
    if not CONFIG_PATH.exists():
        console.print("[yellow]No config found. Run `aegis config --init` first.[/yellow]")
        return
    content = CONFIG_PATH.read_text(encoding="utf-8")
    from rich.syntax import Syntax      # pygments: ~30 ms of CPU nobody else needs
    syntax = Syntax(content, "toml", theme="monokai", line_numbers=True)
    console.print(Panel(syntax, title="aegis config", border_style="cyan"))


def _render_value(value: str) -> str:
    """Coerce a --set value to TOML: int -> float -> bool -> array -> quoted
    string. A `[3000, 5173]` stays an array (so `dev_ports.watch` remains a
    list, not the string "[3000, 5173]")."""
    v = value.strip()
    try:
        int(v)
        return v
    except ValueError:
        pass
    try:
        float(v)
        return v
    except ValueError:
        pass
    if v.lower() in ("true", "false"):
        return v.lower()
    if v.startswith("[") and v.endswith("]"):
        try:
            tomllib.loads(f"v = {v}")
            return v
        except tomllib.TOMLDecodeError:
            pass
    return '"' + v.replace("\\", "\\\\").replace('"', '\\"') + '"'


def set_config(key: str, value: str):
    if not CONFIG_PATH.exists():
        init_config()
    content = CONFIG_PATH.read_text(encoding="utf-8")
    lines = content.split("\n")
    found = False
    for i, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith(key) and "=" in stripped:
            k = stripped.split("=")[0].strip()
            if k == key:
                lines[i] = f"{key} = {_render_value(value)}"
                found = True
                break
    if not found:
        console.print(f"[yellow]Key '{key}' not found in config.[/yellow]")
        return
    CONFIG_PATH.write_text("\n".join(lines), encoding="utf-8")
    console.print(f"[green]Set {key} = {value}[/green]")
    log_action("config_set", f"{key}={value}")


def edit_config():
    import os
    import shlex
    from .platform_compat import IS_WINDOWS
    editor = os.environ.get("EDITOR") or ("notepad" if IS_WINDOWS else "nano")
    if not CONFIG_PATH.exists():
        init_config()
    # posix rules eat the backslashes of C:\\...\\code.cmd
    argv = [a.strip('"') for a in shlex.split(editor, posix=False)] if IS_WINDOWS else shlex.split(editor)
    try:
        subprocess.run(argv + [str(CONFIG_PATH)])
    except OSError as e:
        console.print(f"[red]Could not start the editor {editor!r}: {e}[/]")
