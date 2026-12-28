"""Pytest configuration: make the repo root importable from anywhere.

Allows `import macmon_core.X` and `import macmon` to resolve regardless of the
directory pytest is invoked from (macOS, Linux, Windows CI runners alike).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest


@pytest.fixture(autouse=True)
def _hermetic_linux_sampler(monkeypatch):
    """run_sample() in a test must see neither this machine's volumes, swap and
    PSI nor its /proc: the tests that cover those paths put them back."""
    from macmon_core import aegis, sentinel
    monkeypatch.setattr(aegis, "FAST_SCAN", False)
    monkeypatch.setattr(sentinel, "_linux_vitals", lambda cfg, astate: {})
