"""Notifications: plain words, both languages, right urgency, and no nagging."""
import re
import subprocess
import sys
import xml.dom.minidom

import pytest

from macmon_core import notices, sentinel
from macmon_core.notices import Notice, compose, due

T = "AegisForge"
# every message the engine sends today
ENGINE = [
    (f"{T}: swap climbing", "Swap 5.2 GB, climbing +0.30 GB/min -- reaches the 8 GB critical line in ~9 min at this rate."),
    (f"{T}: memory pressure climbing", "RAM 81%, climbing +1.2%/min -- hits the 90% critical line in ~7 min at this rate."),
    (f"{T}: load catastrophe", "Load 54.1 on 12 cores (4.5x) for 8 samples -- top CPU: tsc 19%, java 7%. Not auto-acted: inspect with 'aegis ps --sort cpu'."),
    (f"{T}: process swarm", "20 headless browser processes (+19 in 5 min), spawned by node cli.js (pid 1388647). Not auto-killed (live workload) -- stop the spawner yourself if unintended."),
    (f"{T}: process swarm", "30 'python3' processes (+15 in 5 min) -- an executable is multiplying. Not auto-killed (live workload); check 'aegis ps --tree'."),
    (f"{T}: leaked orphans", "4 leaked dev processes (parent exited, reparented to PID 1): node x4. Auto-reap is OFF: run 'aegis sentinel --reap-orphans', or enable with --enable-auto --reap."),
    (f"{T}: memory pressure", "RAM 93% used."),
    (f"{T}: runaway process", "Google Chrome Helper is at 187% CPU."),
    (f"{T}: network saturated", "Latency 412 ms -- a transfer is monopolizing the link."),
    (f"{T}: low disk", "9 GB free -- run 'aegis sentinel --force-clean'."),
    (f"{T}: low disk", "/persist (+ /home): 41.2 GB free (95% used). See what fills it: aegis bigfiles /persist"),
    (f"{T}: disk almost full", "/: 1.2 GB free (99% used). See what fills it: aegis bigfiles /"),
    (f"{T}: disk almost full", "/data: 1.2 GB free (99% used). See what fills it: aegis bigfiles /data"),
    (f"{T}: inodes running out", "/tmp: 88% of the inodes (file count) are used while 30 GB look free. At 100% nothing can create a file there. Find the pile: du --inodes -xd1 /tmp | sort -n | tail"),
    (f"{T}: no room for new files", "/tmp: 98% of the inodes (file count) are used while 30 GB look free. At 100% nothing can create a file there."),
    (f"{T}: memory stall", "All tasks waited for memory 12% of the last minute (swap 30.0 GB, RAM 97%): the machine is thrashing. Close the heaviest: aegis ps --sort ram."),
    (f"{T}: high swap", "Swap 30.0 GB -- restart or close some apps."),
    (f"{T}: AI fleet", "17 AI sessions open (claude+codex)."),
    (f"{T}: ollama in memory", "19.6 GB of ollama models loaded and idle (qwen2.5:32b). Unload with: aegis sentinel --unload-ollama"),
    (f"{T}: virtual machine", "A virtual machine (qemu) is holding 6.0 GB. Stop it if you are not using it."),
    (f"{T} auto", "Unloaded 19.6 GB of ollama models (qwen2.5:32b) -- they reload automatically on demand"),
    (f"{T} auto", "Purged inactive RAM (RAM 91%, swap 4 GB)"),
    (f"{T} auto", "Closed 3 idle AI session(s) (RAM critical) -- resumable"),
    (f"{T} auto", "Reaped 2 leaked orphan(s) (PID 1, parent exited, idle): node x2 -- SIGTERM, graceful"),
    (f"{T} auto", "2 leaked orphan(s) look like periodic workers (a home script): left for review -- 'aegis sentinel --reap-orphans'"),
    (f"{T}: security", "Security score 54/100 -- new problem: Firewall. Details: aegis security --scan"),
    (f"{T}: security", "Security score 54/100. Details: aegis security --scan"),
    (T, "Low disk! 8.1GB free. Run `aegis gc --all`"),
    (T, "3 zombies found, run `aegis sweep`"),
    (T, "7+ days since last clean. Run `aegis clean --all`"),
    (T, "Autopilot cannot run `purge` -- passwordless sudo required."),
    (f"{T} THERMAL", "CPU at 96°C! Throttling heavy processes."),
    (f"{T} SECURITY", "Remote access tool detected: AnyDesk (PID 1457)"),
    (f"{T} SECURITY", "Possible crypto miner: xmrig (PID 99, CPU 97%)"),
    (f"{T} SECURITY", "Suspicious connection to port 4444 (Metasploit) -> 203.0.113.9"),
    (f"{T} guard", "Would pause tracker-miner-fs-3 (pid 42, 99% CPU) -- dry-run, nothing changed"),
    (f"{T} guard", "Paused tumblerd (pid 42, 99% CPU); it resumes on its own"),
    (f"{T} guard", "Resumed tumblerd (pid 42)"),
    (f"{T} guard", "could not resume tumblerd (pid 42)"),
    (f"{T} guard", "Hourly action budget used: pause tumblerd (pid 42, 99% CPU) postponed"),
]
JARGON = re.compile(r"aegis \w|--|\bpid\b|\bPID\b|SIGTERM|\bswap\b|orphan|reap|dry-run|samples|`|headless|/min", re.I)


@pytest.mark.parametrize("lang", ["fr", "en"])
@pytest.mark.parametrize("title,msg", ENGINE)
def test_every_alert_is_plain_and_short(title, msg, lang):
    n = compose(title, msg, lang)
    for text in (n.title, n.body):
        assert text and not JARGON.search(text), text
        assert "\\" not in text and "\u2014" not in text
    assert len(n.title) <= 60 and len(n.body) <= 140 and "\n" not in n.title
    assert not n.title.startswith("Aegis") or "installed" in n.title
    assert n.urgency in ("low", "normal", "critical")
    assert n.page in ("overview", "processes", "clean", "security", "sentinel", "disk")


def test_languages_differ_and_numbers_follow():
    title, msg = f"{T}: ollama in memory", "19.6 GB of ollama models loaded and idle (x)."
    assert "19,6 Go" in compose(title, msg, "fr").body
    assert "19.6 GB" in compose(title, msg, "en").body


def test_says_only_what_really_happened():
    """'nothing changed', 'postponed' and 'left for review' must never read as an action."""
    for msg in ("Would pause a (pid 1, 9% CPU) -- dry-run, nothing changed",
                "Hourly action budget used: pause a (pid 1, 9% CPU) postponed",
                "Not lowering the priority of a (pid 1, 9% CPU): this user could not restore it"):
        n = compose(f"{T} guard", msg, "en")
        assert "Nothing was changed" in n.body and n.body.startswith("a "), msg
    assert "nothing was closed" in compose(f"{T} auto", "2 leaked orphan(s) look like periodic workers", "en").body
    assert compose(f"{T} guard", "could not resume x (pid 1)", "en").urgency == "critical"


def test_unknown_alert_is_cleaned_not_lost():
    n = compose(f"{T}: new thing", "Something odd (pid 12). Run `aegis foo --bar`", "en")
    assert n.title == "New thing" and n.body == "Something odd."


def test_language_choice(monkeypatch):
    assert notices.language({"notify_lang": "en"}) == "en"
    for v in ("LC_ALL", "LC_MESSAGES"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("LANG", "fr_FR.UTF-8")
    assert notices.language() == "fr"
    monkeypatch.setenv("LANG", "en_US.UTF-8")
    assert notices.language({}) == "en"


NASTY = Notice('a "quoted" <b>&\'; $(x)', "`y` </toast> & $env:PATH\x07", "critical", "processes")


def _shown(plat):
    calls = []
    ok = notices.show(NASTY, plat, run=lambda argv, **k: calls.append((argv, k)) or subprocess.CompletedProcess(argv, 0))
    assert ok
    return calls[0]


def test_linux_has_name_icon_urgency_and_escaped_body():
    argv, _ = _shown("linux")
    assert argv[argv.index("-a") + 1] == "AegisForge" and argv[argv.index("-u") + 1] == "normal"
    assert argv[argv.index("-i") + 1].endswith("aegisforge.png")
    assert argv[-3:-1] == ["--", NASTY.title] and "&lt;/toast&gt;" in argv[-1]


def test_nothing_stays_on_screen():
    """Even an urgent alert leaves by itself, and does not pile up in the desktop's history."""
    argv, _ = _shown("linux")
    assert argv[argv.index("-t") + 1] == "8000" and "int:transient:1" in argv and "critical" not in argv
    argv, k = _shown("windows")
    assert "ExpirationTime" in argv[-1] and 'duration="short"' in k["env"]["AEGIS_XML"]
    assert [notices.on_screen(u) for u in ("low", "normal", "critical")] == ["low", "normal", "normal"]


def test_windows_text_never_enters_the_script():
    argv, k = _shown("windows")
    assert "quoted" not in argv[-1] and "</toast> &" not in argv[-1]
    doc = xml.dom.minidom.parseString(k["env"]["AEGIS_XML"])
    assert doc.getElementsByTagName("text")[0].firstChild.data == NASTY.title
    assert doc.getElementsByTagName("image")[0].getAttribute("src").endswith("aegisforge.png")


def test_mac_text_travels_as_arguments():
    argv, _ = _shown("mac")
    assert argv[-3:] == ["AegisForge", NASTY.title, NASTY.body]
    assert not any("quoted" in a for a in argv[:-3])


def test_a_missing_notifier_never_raises():
    def boom(*a, **k):
        raise FileNotFoundError
    assert notices.show(NASTY, "linux", run=boom) is False


def test_reminders_space_out_then_start_again():
    st, rings = {}, []
    t0 = 1_000_000
    for m in range(24 * 60):                       # one sample a minute, a whole day, never cleared
        if due(st, "swap", 900, t0 + 60 * m):
            rings.append(m)
    assert rings[:5] == [0, 15, 45, 105, 225]      # 15 min, 30 min, 1 h, 2 h ...
    assert len(rings) <= 8                         # it used to be 96
    later = t0 + 86400 + 3600                      # quiet for an hour: news again
    assert due(st, "swap", 900, later)
    assert not due(st, "swap", 900, later + 60)
    assert due(st, "swap", 900, later + 900)


def test_sentinel_passes_the_page_to_the_desktop(tmp_path, monkeypatch):
    out = tmp_path / "out"
    tool = tmp_path / "tool.py"
    tool.write_text(f"import os, sys\nopen({str(out)!r}, 'w').write(''.join(a + '|' for a in sys.argv[1:] + [os.environ['OPEN']]))\n")
    monkeypatch.setattr(sentinel, "_conf", lambda: {"notify_lang": "en", "notify_env": {"OPEN": "app --page {page}"},
                                                    "notify_cmd": [sys.executable, str(tool), "{title}", "{body}", "{urgency}"]})
    sentinel._notify(f"{T}: low disk", "9 GB free -- run 'aegis sentinel --force-clean'.")
    assert out.read_text() == "The disk is filling up|9 GB left. Free some space with Clean.|normal|app --page clean|"


def test_the_same_setting_decides_the_page_language(monkeypatch):
    from macmon_core import app_webui
    monkeypatch.setattr(sentinel, "_conf", lambda: {"notify_lang": "fr"})
    assert '<html lang="fr" data-lang="fr">' in app_webui.page_html()
    monkeypatch.setattr(sentinel, "_conf", lambda: {"notify_lang": '"><script>'})
    assert '<html lang="en">' in app_webui.page_html()
