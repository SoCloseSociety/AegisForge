#!/usr/bin/env python3
"""PyInstaller entry point for AegisForge.app (the desktop app).

One product, one face: the window shows the app page (``assets/webui``) in the
system's own web view (WKWebView on macOS, WebView2 on Windows), the same page
a Sentinel OS desktop shows. Its actions go through ``macmon_core.app_api.Api``
in-process (every guardrail lives there); the local server behind it only reads.

Fallbacks, in order, so nothing regresses when a dependency is missing:
  1. pywebview absent or failing -> the Qt window (``macmon_core.app_native``)
  2. PySide6 absent              -> the menu-bar agent (``app_menubar.main``),
     which opens the read-only dashboard in the browser
All logic lives in macmon_core so the CLI and the .app share one engine.
Build with ./build_aegisforge.sh.
"""
import sys


def main() -> int:
    try:
        from macmon_core import app_webui
        if app_webui.run_window():   # blocks until the window closes
            return 0
    except Exception as e:
        print(f"AegisForge: the app window failed ({e}); trying the next one", file=sys.stderr)
    try:
        from macmon_core import app_native
    except ImportError:
        app_native = None
    if app_native is not None:
        return app_native.run()
    from macmon_core.app_menubar import main as menubar_main
    return menubar_main()


if __name__ == "__main__":
    raise SystemExit(main())
