"""Everything AegisForge says in a notification, and how each system shows it.

One place on purpose. The engine keeps its precise messages (logs, status.json, the CLI); what
reaches the screen is rewritten here:

* the title says what is happening, the body says what to do, one short sentence each;
* no pid, no command, no engine word: that detail is one click away in the app;
* French or English, following the system (``notify_lang`` in sentinel.conf forces one);
* the AegisForge icon and name on every system;
* it leaves by itself after a few seconds, urgent or not: the app keeps the list of alerts.

``compose()`` is pure. ``show()`` is best effort: a notification that cannot be displayed must
never break the sampler that sent it.
"""
from __future__ import annotations

import html
import locale
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

APP = "AegisForge"
AUMID = "SoClose.AegisForge"          # Windows: the identity a toast is shown under
SHOW_S = 8                             # seconds on screen
ASSETS = Path(__file__).resolve().parents[1] / "assets"
_N = r"([\d.,]+)"


@dataclass(frozen=True)
class Notice:
    title: str
    body: str
    urgency: str = "normal"           # low | normal | critical
    page: str = "overview"            # the app page that answers it


# (what the engine wrote, urgency, page, (title, body) in English, the same in French).
# The pattern runs on "title | message"; \1 \2 are its groups.
_RULES: list[tuple[str, str, str, tuple[str, str], tuple[str, str]]] = [
    (rf"swap climbing \| Swap {_N} GB.*in ~(\d+) min", "normal", "overview",
     ("Memory is overflowing", r"In \2 min the machine will slow down. Close a heavy app."),
     ("La mémoire déborde", r"Dans \2 min, la machine va ralentir. Fermez une appli lourde.")),
    (rf"memory pressure climbing \| RAM {_N}%.*in ~(\d+) min", "normal", "processes",
     ("Memory is filling up", r"\1% used, full in about \2 min. Close what you no longer use."),
     ("La mémoire se remplit", r"\1 % utilisés, pleine dans \2 min environ. Fermez ce qui ne sert plus.")),
    (rf"memory pressure \| RAM {_N}%", "normal", "processes",
     ("Memory is almost full", r"\1% used. Close what you no longer use."),
     ("La mémoire est presque pleine", r"\1 % utilisés. Fermez ce qui ne sert plus.")),
    (rf"swap[^|]*\| (?:Swap )?{_N} GB", "normal", "overview",
     ("Memory is overflowing", r"\1 GB had to be set aside. Restart the heaviest apps."),
     ("La mémoire déborde", r"\1 Go ont dû être mis de côté. Relancez les applis les plus lourdes.")),
    (r"load catastrophe \|.*top CPU: ([^ ,|]+)", "critical", "processes",
     ("The machine is overloaded", r"\1 is using the most. See what can wait."),
     ("La machine est surchargée", r"C'est surtout \1. Voyez ce qui peut attendre.")),
    (r"load catastrophe", "critical", "processes",
     ("The machine is overloaded", "See what can wait."),
     ("La machine est surchargée", "Voyez ce qui peut attendre.")),
    (rf"runaway process \| (.+) is at {_N}% CPU", "normal", "processes",
     (r"\1 is running flat out", "If you are not waiting for it, you can close it."),
     (r"\1 tourne à fond", "Si vous n'attendez rien de lui, vous pouvez le fermer.")),
    (r"process swarm \| (\d+) headless browser", "normal", "processes",
     ("Hidden browsers are piling up", r"\1 are open. Stop the program that starts them if you did not mean it."),
     ("Des navigateurs invisibles s'accumulent", r"\1 sont ouverts. Arrêtez le programme qui les lance si ce n'est pas voulu.")),
    (r"process swarm \| (\d+) '([^']+)' processes", "normal", "processes",
     (r"\2 keeps opening copies of itself", r"\1 are running. Stop it if you did not mean it."),
     (r"\2 se multiplie", r"\1 copies tournent. Arrêtez-le si ce n'est pas voulu.")),
    (r"leaked orphans \| (\d+)", "low", "sentinel",
     ("Forgotten processes are still running", r"\1 left by a closed program. Nothing was stopped without your say."),
     ("Des processus oubliés tournent encore", r"\1 laissés par un programme fermé. Rien n'a été arrêté sans votre accord.")),
    (r"network saturated", "low", "overview",
     ("The network is saturated", "A transfer is taking the whole line. It will ease off when it ends."),
     ("Le réseau est saturé", "Un transfert prend toute la ligne. Cela passera quand il sera fini.")),
    (rf"disk almost full \| (/\S+)[^:]*: {_N} GB free", "critical", "clean",
     ("A disk is almost full", r"\2 GB left on \1. Free some space with Clean."),
     ("Un disque est presque plein", r"Il reste \2 Go sur \1. Libérez de la place avec Nettoyer.")),
    (rf"disk almost full \| .*?{_N} GB free", "critical", "clean",
     ("The disk is almost full", r"\1 GB left. Free some space with Clean."),
     ("Le disque est presque plein", r"Il reste \1 Go. Libérez de la place avec Nettoyer.")),
    (rf"low disk \| (/\S+)[^:]*: {_N} GB free", "normal", "clean",
     ("A disk is filling up", r"\2 GB left on \1. Free some space with Clean."),
     ("Un disque se remplit", r"Il reste \2 Go sur \1. Libérez de la place avec Nettoyer.")),
    (rf"(?i)low disk\W.*?{_N} ?GB free", "normal", "clean",
     ("The disk is filling up", r"\1 GB left. Free some space with Clean."),
     ("Le disque se remplit", r"Il reste \1 Go. Libérez de la place avec Nettoyer.")),
    (r"no room for new files", "critical", "disk",
     ("No more files can be created", "Millions of small files fill the disk. Open Disk to find them."),
     ("Plus aucun fichier ne peut être créé", "Des millions de petits fichiers remplissent le disque. Ouvrez Disque pour les trouver.")),
    (rf"inodes running out \|.*?{_N}% of the inodes", "normal", "disk",
     ("Too many small files", r"\1% of the room for files is used. Open Disk to find them."),
     ("Trop de petits fichiers", r"\1 % de la place pour les fichiers est prise. Ouvrez Disque pour les trouver.")),
    (r"memory stall", "critical", "processes",
     ("The machine is short of memory", "Everything is waiting for it. Close the heaviest app."),
     ("La machine manque de mémoire", "Tout attend après elle. Fermez l'appli la plus lourde.")),
    (r"graphics card lost \| (\d+) of (\d+)", "critical", "overview",
     ("A graphics card stopped answering", r"\1 of \2 answer. A restart usually brings it back."),
     ("Une carte graphique ne répond plus", r"\1 sur \2 répondent. Un redémarrage la ramène en général.")),
    (r"graphics card too hot \| .*? is at (\d+) C", "critical", "overview",
     ("A graphics card is too hot", r"\1 °C, it is slowing down. Check the airflow around it."),
     ("Une carte graphique chauffe trop", r"\1 °C, elle ralentit. Vérifiez l'air autour d'elle.")),
    (r"graphics card hot \| .*? is at (\d+) C", "normal", "overview",
     ("A graphics card is getting hot", r"\1 °C, close to its limit. Check the airflow around it."),
     ("Une carte graphique chauffe", r"\1 °C, près de sa limite. Vérifiez l'air autour d'elle.")),
    (r"AI fleet \| (\d+)", "low", "processes",
     ("Many AI sessions are open", r"\1 are open. Close the ones you have finished with."),
     ("Beaucoup de sessions IA ouvertes", r"\1 sont ouvertes. Fermez celles qui sont finies.")),
    (rf"ollama in memory \| {_N} GB", "low", "processes",
     ("An idle AI model is holding memory", r"\1 GB can be given back. It reloads on demand."),
     ("Un modèle IA inactif occupe la mémoire", r"\1 Go récupérables. Il revient à la demande.")),
    (rf"virtual machine \|.*holding {_N} GB", "low", "processes",
     ("A virtual machine is holding memory", r"\1 GB. Stop it if you are not using it."),
     ("Une machine virtuelle occupe la mémoire", r"\1 Go. Arrêtez-la si elle ne sert pas.")),
    (rf"auto \| Unloaded {_N} GB", "low", "sentinel",
     ("Memory given back", r"\1 GB freed: idle AI models were unloaded. They reload on demand."),
     ("Mémoire rendue", r"\1 Go libérés : les modèles IA inactifs sont déchargés. Ils reviennent à la demande.")),
    (r"Purged inactive RAM|Ran purge", "low", "sentinel",
     ("Memory given back", "Inactive memory was freed. Nothing was closed."),
     ("Mémoire rendue", "La mémoire inactive est libérée. Rien n'a été fermé.")),
    (r"auto \| Closed (\d+) idle AI", "normal", "sentinel",
     ("Idle AI sessions closed", r"\1 closed because memory was full. You can resume them."),
     ("Sessions IA inactives fermées", r"\1 fermées, la mémoire était pleine. Vous pouvez les reprendre.")),
    (r"auto \| Reaped (\d+)", "low", "sentinel",
     ("Forgotten processes closed", r"\1 left behind by a closed program."),
     ("Processus oubliés fermés", r"\1 laissés par un programme fermé.")),
    (r"auto \| (\d+) leaked orphan", "low", "sentinel",
     ("Forgotten processes to check", r"\1 may still be useful, so nothing was closed. Open Watch."),
     ("Processus oubliés à vérifier", r"\1 servent peut-être encore, rien n'a été fermé. Ouvrez Veille.")),
    (r"pressure \| Paused", "normal", "sentinel",
     ("Background work is on hold", "Memory was running out. It resumes by itself within 2 minutes."),
     ("Des travaux de fond sont en pause", "La mémoire manquait. Ils reprennent tout seuls, en 2 minutes au plus.")),
    (r"pressure \| Freed", "normal", "sentinel",
     ("A frozen app was freed", "Its crash reporter was blocking it. Nothing was closed."),
     ("Une appli figée est débloquée", "Son rapporteur de plantage la bloquait. Rien n'a été fermé.")),
    (r"pressure \| Memory still", "critical", "processes",
     ("The machine lacks memory", "Pauses were not enough. Close a heavy app or a session."),
     ("La machine manque de mémoire", "Les pauses n'ont pas suffi. Fermez une appli lourde ou une session.")),
    (r"guard \| could not", "critical", "sentinel",
     ("A process may still be paused", "AegisForge could not wake it up. Open Watch to do it."),
     ("Un processus est peut-être resté en pause", "AegisForge n'a pas pu le réveiller. Ouvrez Veille pour le faire.")),
    (r"security \| Security score (\d+)/100 -- new problem: ([^|]*?)\. Details", "critical", "security",
     ("A security point needs fixing", r"\2. Open Security to see how."),
     ("Un point de sécurité est à corriger", r"\2. Ouvrez Protection pour voir comment.")),
    (r"security \| Security score (\d+)/100", "normal", "security",
     ("Protection could be better", r"Score \1 out of 100. Open Security to see what to fix."),
     ("La protection peut être meilleure", r"Note de \1 sur 100. Ouvrez Protection pour voir quoi corriger.")),
    (r"THERMAL.*?(\d+)°C", "critical", "processes",
     ("The processor is too hot", r"\1 °C. Heavy processes were slowed down."),
     ("Le processeur chauffe trop", r"\1 °C. Les processus lourds ont été ralentis.")),
    (r"Suspicious connection", "critical", "security",
     ("A suspicious connection is open", "A program is talking to an address often used by malware. Open Security."),
     ("Une connexion suspecte est ouverte", "Un programme parle à une adresse souvent utilisée par des virus. Ouvrez Protection.")),
    (r"Remote access tool detected: (.+?) \(PID", "normal", "security",
     (r"\1 can control this machine", "If you did not open it, close it."),
     (r"\1 peut contrôler cette machine", "Si vous ne l'avez pas ouvert, fermez-le.")),
    (r"Possible crypto miner: (.+?) \(PID", "critical", "security",
     ("A program may be mining crypto", r"\1 is using the processor. If you do not know it, close it."),
     ("Un programme mine peut-être de la crypto", r"\1 occupe le processeur. Si vous ne le connaissez pas, fermez-le.")),
    (r"Process running from temp dir: (.+?) \(", "normal", "security",
     (r"\1 runs from a temporary folder", "Installers do it, malware too. Close it if you do not know it."),
     (r"\1 tourne depuis un dossier temporaire", "Un installateur fait cela, un virus aussi. Fermez-le si vous ne le connaissez pas.")),
    (r"(\d+) zombies found", "low", "processes",
     ("Finished processes are lingering", "They use nothing. They go away with the program that started them."),
     ("Des processus finis traînent", "Ils ne consomment rien et partiront avec le programme qui les a lancés.")),
    (r"(\d+) orphans detected", "low", "processes",
     ("Forgotten processes are still running", r"\1 left by closed programs. See them in Processes."),
     ("Des processus oubliés tournent encore", r"\1 laissés par des programmes fermés. Voyez-les dans Processus.")),
    (rf"Browser using {_N} GB", "low", "processes",
     ("Your browser is using a lot of memory", r"\1 GB. Close a few tabs."),
     ("Votre navigateur prend beaucoup de mémoire", r"\1 Go. Fermez quelques onglets.")),
    (r"since last clean", "low", "clean",
     ("Time for a quick clean", "The last one was more than a week ago."),
     ("Un petit nettoyage ?", "Le dernier date de plus d'une semaine.")),
    (r"cannot run `?purge", "normal", "sentinel",
     ("Automatic memory release is not ready", "It needs a permission. Open Watch."),
     ("La libération automatique n'est pas prête", "Il lui manque une autorisation. Ouvrez Veille.")),
    (r"action unavailable \| (.+) has no in-app form", "low", "overview",
     ("Not available here", r"\1 only runs from a terminal."),
     ("Indisponible ici", r"\1 se lance seulement depuis un terminal.")),
    (r"aegis not found", "normal", "overview",
     ("AegisForge is not installed completely", "Install it again to use the menu."),
     ("AegisForge n'est pas complètement installé", "Réinstallez-le pour utiliser le menu.")),
    (r"dashboard (?:unavailable|failed)", "normal", "overview",
     ("The window did not open", "Try again. If it goes on, restart AegisForge."),
     ("La fenêtre ne s'est pas ouverte", "Réessayez. Si cela continue, relancez AegisForge.")),
    (r"^Aegis\w*: (.+) failed \| ([^|]*)", "normal", "overview",
     (r"\1 did not work", r"\2"), (r"\1 n'a pas marché", r"\2")),
    (r"test notification", "low", "overview",
     ("Notifications work", "AegisForge will tell you here when something needs you."),
     ("Les notifications marchent", "AegisForge vous préviendra ici quand il faudra agir.")),
]
_COMPILED = [(re.compile(p, re.S), *rest) for p, *rest in _RULES]
_WHO = re.compile(r"(?:Would (?:lower the priority of|pause|stop)|Lowered the priority of|Paused|Stopped|Resumed|"
                  r"Not lowering the priority of|postponed|: (?:lower the priority of|pause|stop))?\s*([^:|]+?) \(pid \d+")
# what the guard really did (first words of its message); anything else = nothing was changed
_GUARD = {
    "Lowered": (("Process slowed down", r"\1 was taking too much. It keeps running, at a lower priority."),
                ("Processus ralenti", r"\1 prenait trop de place. Il continue, avec moins de priorité.")),
    "Paused": (("Process paused", r"\1 was slowing the machine down. It resumes by itself."),
               ("Processus mis en pause", r"\1 ralentissait la machine. Il reprendra tout seul.")),
    "Resumed": (("Process resumed", r"\1 is running again."), ("Processus repris", r"\1 tourne à nouveau.")),
    "Stopped": (("Process stopped", r"\1 was slowing the machine down for too long."),
                ("Processus arrêté", r"\1 ralentissait la machine depuis trop longtemps.")),
    "": (("A process is working hard", r"\1 slows the machine down. Nothing was changed."),
         ("Un processus force", r"\1 ralentit la machine. Rien n'a été changé.")),
}


def language(conf: dict | None = None) -> str:
    """'fr' or 'en': sentinel.conf, then the environment, then the system."""
    forced = str((conf or {}).get("notify_lang") or "").lower()[:2]
    if forced in ("fr", "en"):
        return forced
    for var in ("LC_ALL", "LC_MESSAGES", "LANG"):
        v = os.environ.get(var, "")
        if v and v.split(".")[0] not in ("C", "POSIX"):
            return "fr" if v.lower().startswith("fr") else "en"
    try:
        if sys.platform == "darwin":
            r = subprocess.run(["defaults", "read", "-g", "AppleLanguages"], capture_output=True, text=True,
                               timeout=3, stdin=subprocess.DEVNULL)
            m = re.search(r"[a-z]{2}", r.stdout or "")
            return "fr" if m and m.group(0) == "fr" else "en"
        if sys.platform == "win32":
            import ctypes
            return "fr" if ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF == 0x0C else "en"
        return "fr" if (locale.getlocale()[0] or "").lower().startswith("fr") else "en"
    except Exception:
        return "en"


def _short(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit - 1].rsplit(" ", 1)[0].rstrip(" ,;:-") + "…"


def compose(title: str, msg: str, lang: str = "en", urgency: str | None = None) -> Notice:
    """The notice for an engine alert. An alert nobody described yet still comes out clean:
    brand prefix, commands and pids removed."""
    i = 1 if lang == "fr" else 0
    sep = "," if lang == "fr" else "."
    raw = f"{title} | {msg}"

    def fill(m, tpl):
        def group(g):
            v = m.group(int(g.group(1))) or ""
            return v.replace(".", sep) if re.fullmatch(r"\d+\.\d+", v) else v
        return re.sub(r"\\(\d)", group, tpl)
    for rx, urg, page, *texts in _COMPILED:
        m = rx.search(raw)
        if m:
            t, b = (fill(m, x) for x in texts[i])
            return Notice(_short(t, 60), _short(b, 140), urgency if urgency == "critical" else urg, page)
    if re.search(r"\bguard \|", raw):
        m = _WHO.search(msg)
        who = m.group(1).strip() if m else ("Un processus" if i else "A process")
        t, b = _GUARD.get(msg.split(" ", 1)[0], _GUARD[""])[i]
        return Notice(t, _short(b.replace(r"\1", who), 140), urgency or "low", "sentinel")
    t = re.sub(r"^Aegis\w*\b[\s:]*", "", title).strip()
    b = re.sub(r"\s*\((?:pid|PID) ?\d+[^)]*\)", "", msg)
    b = re.sub(r"[,;.]?\s*(?:--\s*)?(?:Details|[Rr]un|[Uu]nload with|[Ii]nspect with)?:?\s*[`'\"]?aegis [^.`'\"]*[`'\"]?\.?\s*$", ".", b)
    t = t[:1].upper() + t[1:] if t else APP
    return Notice(_short(t, 60), _short(b, 140), urgency or "normal", "overview")


def icon(ext: str = "png") -> str:
    p = ASSETS / f"aegisforge.{ext}"
    return str(p) if p.is_file() else ""


# Windows PowerShell 5.1 (always present). The texts travel in the environment, never inside the
# script, so nothing in a process name can become code. HKCU only: the name and icon of the toast.
_WIN_TOAST = r"""
$ErrorActionPreference='Stop'
try {
  $k='HKCU:\Software\Classes\AppUserModelId\' + $env:AEGIS_ID
  if (-not (Test-Path $k)) { New-Item -Path $k -Force > $null }
  Set-ItemProperty -Path $k -Name DisplayName -Value 'AegisForge'
  if ($env:AEGIS_ICON) { Set-ItemProperty -Path $k -Name IconUri -Value $env:AEGIS_ICON }
  [Windows.UI.Notifications.ToastNotificationManager,Windows.UI.Notifications,ContentType=WindowsRuntime] > $null
  [Windows.Data.Xml.Dom.XmlDocument,Windows.Data.Xml.Dom,ContentType=WindowsRuntime] > $null
  $x=New-Object Windows.Data.Xml.Dom.XmlDocument
  $x.LoadXml($env:AEGIS_XML)
  $t=New-Object Windows.UI.Notifications.ToastNotification $x
  $t.Tag=$env:AEGIS_TAG
  $t.Group='aegis'
  $t.ExpirationTime=[DateTimeOffset]::Now.AddSeconds(60)
  [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($env:AEGIS_ID).Show($t)
} catch {
  Add-Type -AssemblyName System.Windows.Forms,System.Drawing
  $n=New-Object System.Windows.Forms.NotifyIcon
  $n.Icon=[System.Drawing.SystemIcons]::Information
  if ($env:AEGIS_ICO) { try { $n.Icon=New-Object System.Drawing.Icon $env:AEGIS_ICO } catch {} }
  $n.Visible=$true
  $n.ShowBalloonTip(5000,$env:AEGIS_T,$env:AEGIS_B,'None')
  Start-Sleep -Seconds 6
  $n.Dispose()
}
"""


def _clean(s: str) -> str:
    return "".join(c for c in s if c >= " " or c == "\n").strip() or " "


def toast_xml(n: Notice) -> str:
    ico = icon()
    img = f'<image placement="appLogoOverride" src="{html.escape(Path(ico).as_uri())}"/>' if ico else ""
    return (f'<toast duration="short"><visual><binding template="ToastGeneric">'
            f"<text>{html.escape(_clean(n.title))}</text><text>{html.escape(_clean(n.body))}</text>{img}</binding></visual>"
            f'<audio {"silent=" + chr(34) + "true" + chr(34) if n.urgency == "low" else "src=" + chr(34) + "ms-winsoundevent:Notification.Default" + chr(34)}/></toast>')


def on_screen(urgency: str) -> str:
    """The urgency given to the desktop. "critical" bubbles stay until they are clicked (freedesktop
    rule), so it is never sent: nothing may pile up on the screen."""
    return "low" if urgency == "low" else "normal"


def show(n: Notice, os_name: str | None = None, run=subprocess.run) -> bool:
    """Display it with the system's own notifier. True when the notifier accepted it."""
    plat = os_name or ("mac" if sys.platform == "darwin" else "windows" if sys.platform == "win32" else "linux")
    opts = {"capture_output": True, "stdin": subprocess.DEVNULL}
    try:
        if plat == "mac":
            # Script Editor owns this fallback banner: the brand goes in the title, the fact in the
            # subtitle. Arguments, not string interpolation: no escaping to get wrong.
            r = run(["osascript", "-e", "on run a", "-e",
                     "display notification (item 3 of a) with title (item 1 of a) subtitle (item 2 of a)",
                     "-e", "end run", APP, n.title, n.body], timeout=5, **opts)
        elif plat == "windows":
            env = dict(os.environ, AEGIS_ID=AUMID, AEGIS_ICON=icon(), AEGIS_ICO=icon("ico"), AEGIS_T=_clean(n.title),
                       AEGIS_B=_clean(n.body), AEGIS_XML=toast_xml(n), AEGIS_TAG=n.page)
            from .platform_compat import no_window, powershell_exe
            r = run([powershell_exe(), "-NoProfile", "-NonInteractive", "-Command", _WIN_TOAST], timeout=20, env=env,
                    **no_window(), **opts)
        else:
            # desktops read the body as markup: "<" or "&" in a name must stay text
            r = run(["notify-send", "-a", APP, "-u", on_screen(n.urgency), "-t", str(SHOW_S * 1000),
                     "-i", icon() or "security-high", "-h", "int:transient:1",
                     "-h", "string:desktop-entry:aegisforge", "--", n.title, html.escape(n.body, quote=False)],
                    timeout=5, **opts)
        return getattr(r, "returncode", 1) == 0
    except (OSError, subprocess.SubprocessError, ValueError):
        return False


# ── how often the same alert may come back ──────────────────────────────────
CALM_S = 1800          # gone for that long = over: the next one is news again
LONGEST_S = 12 * 3600


def due(state: dict, key: str, cooldown: int, now: float) -> bool:
    """May ``key`` ring now? Call it on every sample where its condition holds.

    The first alert rings at once, the reminder after ``cooldown``, then twice as long each time (12 h at
    most) for as long as the condition never stops. Once it has been quiet for half an hour, the
    count starts again. ``state[key]`` stays the timestamp of the last ring, as before.
    """
    rep = state.setdefault("_repeat", {})
    r = rep.get(key) if isinstance(rep.get(key), dict) else {}
    n = int(r.get("n", 0)) if now - r.get("seen", 0) < CALM_S else 0
    wait = max(cooldown, min(LONGEST_S, cooldown * 2 ** max(0, n - 1)))
    ring = now - state.get(key, 0) >= wait
    if ring:
        state[key], n = now, min(n + 1, 12)
    rep[key] = {"n": n, "seen": now}
    return ring
