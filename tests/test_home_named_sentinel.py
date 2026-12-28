"""The account name is not evidence (Sentinel OS: the default login is "sentinel")."""
import pytest

from macmon_core import aegis, guard

ME = "sentinel"
HOME = "/home/sentinel/"


@pytest.fixture(autouse=True)
def _home(monkeypatch):
    monkeypatch.setattr(aegis, "_ME", ME)
    monkeypatch.setattr(aegis, "_HOME_ROOTS", (HOME,))
    monkeypatch.setattr(aegis, "_HOME_PROTECTED", (HOME + ".claude/",))


def _p(name, cmd, exe=""):
    return {"pid": 999_999, "ppid": 1, "name": name, "cmd": cmd, "exe": exe, "user": ME}


def test_a_home_path_alone_does_not_protect():
    assert aegis.never_touch(_p("python3", "python3 /home/sentinel/work/job.py")) is None


@pytest.mark.parametrize("cmd", [
    "python3 /usr/lib/sentinel/agent.py",
    "python3 /home/sentinel/sentinel/agent.py",
    "python3 /home/sentinel/NeoBot/bot.py",
])
def test_the_real_engine_and_brain_stay_protected(cmd):
    assert (aegis.never_touch(_p("python3", cmd)) or "").startswith("protected (")


def test_the_agent_infrastructure_stays_protected():
    assert aegis.never_touch(_p("node", "node /home/sentinel/.claude/hooks/x.js")) == "protected (~/.claude)"


@pytest.mark.parametrize("name", ["git", "rsync", "ssh", "apt-get", "dpkg", "adb", "postgres", "pg_dump"])
def test_an_operation_in_progress_is_never_a_silent_target(name):
    assert aegis.never_touch(_p(name, name + " something")) == "protected name"


def test_the_guard_uses_the_same_rule():
    ok, why = guard.eligible(_p("tumblerd", "/x/tumblerd /home/sentinel/Images"), {}, units=[], me=ME)
    assert ok, why
