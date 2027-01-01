"""Show the stuck test on the run's page (tests/conftest.py writes the file): reading the log needs an account."""
import os
from pathlib import Path

f = Path(os.environ["AEGIS_STUCK_FILE"])
if f.exists():
    text = f.read_text(encoding="utf-8", errors="replace")[:2500]
    print("::error title=stuck test::" + text.replace("%", "%25").replace("\r", "").replace("\n", "%0A"))
else:
    print("no stuck test")
