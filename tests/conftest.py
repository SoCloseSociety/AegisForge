"""Pytest configuration: make the repo root importable from anywhere.

Allows `import macmon_core.X` and `import macmon` to resolve regardless of the
directory pytest is invoked from (macOS, Linux, Windows CI runners alike).
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest


@pytest.fixture(autouse=True)
def _hermetic_linux_sampler(monkeypatch):
    """run_sample() in a test must see neither this machine's volumes, swap and
    PSI nor its /proc: the tests that cover those paths put them back."""
    from macmon_core import aegis, autotune, gpu, notices, sentinel
    monkeypatch.setattr(aegis, "FAST_SCAN", False)
    monkeypatch.setattr(sentinel, "_linux_vitals", lambda cfg, astate: {})
    # thresholds must not depend on the machine that runs the tests, nor its graphics cards
    monkeypatch.setattr(autotune, "profile", lambda hw=None: {})
    monkeypatch.setattr(gpu, "cards", lambda *a, **k: [])
    monkeypatch.setattr(gpu, "nvidia_asleep", lambda *a, **k: False)
    # ... nor its policy files, whose notify_cmd would put a test's alert on the real screen
    from pathlib import Path
    monkeypatch.setattr(sentinel, "SYSTEM_CONF", Path("/nonexistent/aegis-system.json"))
    monkeypatch.setattr(sentinel, "CONF", Path("/nonexistent/aegis-user.json"))
    real_show = notices.show
    monkeypatch.setattr(notices, "show", lambda n, os_name=None, run=None: real_show(n, os_name, run) if run else False)


STUCK_AFTER = float(os.environ.get("AEGIS_STUCK_AFTER", 120))
_running = {"test": None, "since": 0.0}


def pytest_configure(config):
    """On GitHub, a test that never ends is named, with the line it waits on,
    and the job stops: it used to burn the six-hour limit and say nothing."""
    if not os.environ.get("GITHUB_ACTIONS"):
        return
    import threading
    out = os.dup(1)                                  # the real output: a running test has its own captured
    main = threading.main_thread().ident

    def watch():
        import time
        import traceback
        while True:
            time.sleep(min(5, STUCK_AFTER / 2))
            test, since = _running["test"], _running["since"]
            if test and time.monotonic() - since > STUCK_AFTER:
                stack = "".join(traceback.format_stack(sys._current_frames()[main])[-6:])
                text = f"{test}\nstuck for {STUCK_AFTER:.0f} s\n{stack[-1500:]}"
                os.write(out, ("\n::error title=stuck test::" + text.replace("%", "%25").replace("\n", "%0A") + "\n").encode())
                os._exit(1)

    threading.Thread(target=watch, daemon=True, name="stuck-test-watch").start()


def pytest_runtest_logstart(nodeid, location):
    import time
    _running.update(test=nodeid, since=time.monotonic())


def pytest_runtest_logfinish(nodeid, location):
    _running["test"] = None


def pytest_terminal_summary(terminalreporter):
    """On GitHub, show each failure on the run's page: reading the log needs an account."""
    if not os.environ.get("GITHUB_ACTIONS"):
        return
    bad = terminalreporter.stats.get("failed", []) + terminalreporter.stats.get("error", [])
    for n in range(0, len(bad), max(1, -(-len(bad) // 9))):          # at most ten notes are kept per step
        text = "\n\n".join(f"{r.nodeid}\n{str(r.longrepr)[-700:]}" for r in bad[n:n + max(1, -(-len(bad) // 9))])
        terminalreporter.write_line("::error title=pytest::" + text.replace("%", "%25").replace("\r", "").replace("\n", "%0A"))


@pytest.fixture(autouse=True)
def _no_real_data_disk(monkeypatch):
    """`aegis gc` also looks on data disks: a test that removes what it finds must
    never be handed a real project."""
    from macmon_core import gc
    monkeypatch.setattr(gc, "_data_volumes", list)


@pytest.fixture(autouse=True)
def _nothing_real_goes_to_the_trash(monkeypatch):
    """A test that forgets to point HOME elsewhere must fail, not clean this machine."""
    import shutil
    import tempfile

    from macmon_core import cleaner, duplicates, gc, uninstaller
    allowed = tuple(os.path.realpath(d) + os.sep for d in {tempfile.gettempdir(), "/tmp"})

    def only_temporary(real):
        def guarded(path, *a, **k):
            where = os.path.join(os.path.realpath(os.path.dirname(os.path.abspath(str(path)))), "")
            assert where.startswith(allowed), f"a test tried to remove {path}"
            return real(path, *a, **k)
        return guarded
    monkeypatch.setattr(shutil, "rmtree", only_temporary(shutil.rmtree))
    for mod in (cleaner, duplicates, gc, uninstaller):
        if getattr(mod, "send2trash", None):
            monkeypatch.setattr(mod, "send2trash", only_temporary(mod.send2trash))
    # the page also lists the package caches: the real ones are not a test's business
    monkeypatch.setattr(gc, "package_caches", list)
