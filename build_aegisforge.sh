#!/usr/bin/env bash
# AegisForge.app -- reproducible macOS build (windowed .app via PyInstaller).
# Mirrors the fleet's build_sentinel.sh pattern: --windowed + --icon, a normal
# windowed app (Dock icon + native pywebview dashboard window; LSUIElement is
# stripped in step 4), ad-hoc codesign. NOT the CLI: the public
# `aegis` CLI stays a plain console tool with no rumps/pyobjc dependency.
#
# Usage:
#   ./build_aegisforge.sh            # build dist/AegisForge.app
#   ./build_aegisforge.sh --dmg      # also wrap it in a .dmg
#   WITH_QT=1 ./build_aegisforge.sh  # also bundle the Qt fallback window (much bigger)
#
# Heavy build: on a memory-pressured Mac run `sudo purge` (or free RAM) first.
set -euo pipefail
cd "$(dirname "$0")"

APP_NAME="AegisForge"
BUNDLE_ID="co.soclose.aegisforge"
VENV="${VENV:-.venv}"
PY="$VENV/bin/python"
PYI="$VENV/bin/pyinstaller"
ICNS="assets/aegisforge.icns"
say() { printf '\033[36m==>\033[0m %s\n' "$*"; }

[ -x "$PY" ] || { echo "no venv at $VENV -- create one and pip install -e '.[app]'"; exit 1; }

# 1. Build deps (kept OUT of the CLI's runtime deps -- they live here only).
say "Ensuring build deps (rumps, pyobjc, pyinstaller) in $VENV"
# pyinstaller-hooks-contrib's hook-webview.py only covers the WINDOWS backends;
# on macOS it is the explicit `--collect-all webview` below (plus the pyobjc
# hidden imports) that pulls the cocoa backend + WebKit bridge into the bundle.
# hooks-contrib stays installed: harmless, and it covers other deps.
# The app shows assets/webui in the system web view; rumps is the menu-bar fallback.
# Qt (PySide6, hundreds of MB) is a fallback the system web view makes unnecessary.
QT_ARGS=()
if [ "${WITH_QT:-0}" = 1 ]; then
  "$PY" -m pip install -q --upgrade "PySide6>=6.6" >/dev/null
  QT_ARGS=(--collect-all PySide6 --collect-all shiboken6)
else
  QT_ARGS=(--exclude-module PySide6 --exclude-module shiboken6 --exclude-module macmon_core.app_native)
fi
"$PY" -m pip install -q --upgrade -r requirements.txt "pywebview>=5" "rumps>=0.4" "pyobjc-framework-Cocoa>=10" \
  "pyobjc-framework-WebKit>=10" pyinstaller pyinstaller-hooks-contrib >/dev/null

# 2. The icons (app + menu bar) are committed: scripts/make_icons.py makes them.

# 3. Freeze. --windowed = .app bundle; collect the package + native-heavy deps
# so the frozen app does not die with ModuleNotFoundError (the build_sentinel.sh
# lesson). pywebview (native window) + rumps (menu-bar fallback) need explicit
# collection of their data files and pyobjc bridges.
say "PyInstaller freeze -> dist/$APP_NAME.app"
rm -rf "build/$APP_NAME" "dist/$APP_NAME.app"
"$PYI" --noconfirm --windowed --name "$APP_NAME" \
  --icon "$ICNS" \
  --osx-bundle-identifier "$BUNDLE_ID" \
  --collect-submodules macmon_core \
  "${QT_ARGS[@]}" \
  --collect-all webview \
  --collect-all objc \
  --collect-all rumps \
  --hidden-import psutil --hidden-import rich \
  --hidden-import WebKit --hidden-import Foundation --hidden-import AppKit \
  --add-data "assets:assets" \
  aegisforge_app.py

APP="dist/$APP_NAME.app"
[ -d "$APP" ] || { echo "build failed: $APP not produced"; exit 1; }

# 3b. Slim the bundle (only with Qt inside). `--collect-all PySide6` pulls ALL of Qt (QtWebEngineCore
# alone is ~285 MB, plus Qt3D / Quick / Qml / Multimedia / Charts / Designer, the
# QML runtime, the Assistant/Designer/Linguist dev apps ...). A Qt WIDGETS app
# imports none of it, so prune every framework, Python binding and plugin outside
# a small keep-list -> ~650 MB down to ~185 MB. Keep QtCore/Gui/Widgets (+ DBus,
# Svg, Network, PrintSupport, OpenGL) and the cocoa platform plugin. Done BEFORE
# codesign so the signature covers the slimmed tree.
if [ "${WITH_QT:-0}" = 1 ]; then
say "Slimming PySide6 (dropping unused Qt modules: ~650 MB -> ~185 MB)"
PS="$APP/Contents/Frameworks/PySide6"
KEEP='QtCore|QtGui|QtWidgets|QtDBus|QtSvg|QtSvgWidgets|QtNetwork|QtPrintSupport|QtOpenGL|QtOpenGLWidgets'
for f in "$PS"/Qt/lib/*.framework; do
  b="$(basename "$f" .framework)"; echo "$b" | grep -qE "^($KEEP)\$" || rm -rf "$f"
done
find "$APP" \( -name "Qt*.abi3.so" -o -name "Qt*.pyi" \) | while read -r f; do
  b="$(basename "$f" | sed 's/\..*//')"; echo "$b" | grep -qE "^($KEEP)\$" || rm -f "$f"
done
rm -rf "$PS"/Qt/qml "$APP"/Contents/Resources/PySide6/Qt/qml "$PS"/*.app \
       "$APP"/Contents/Resources/PySide6/*.app 2>/dev/null || true
find "$APP" -name "QtWebEngineProcess.app" -exec rm -rf {} + 2>/dev/null || true
for d in "$PS"/Qt/plugins/*; do
  bn="$(basename "$d")"
  echo "$bn" | grep -qE "^(platforms|styles|imageformats|iconengines|generic|platforminputcontexts)$" || rm -rf "$d"
done
fi

# 4. A normal windowed app (Dock icon + a native pywebview window), like the
# fleet's Sentinel -- NOT an LSUIElement menu-bar-only agent (that showed no
# window, so the app looked like it "didn't open").
PLIST="$APP/Contents/Info.plist"
/usr/libexec/PlistBuddy -c "Delete :LSUIElement" "$PLIST" 2>/dev/null || true
/usr/libexec/PlistBuddy -c "Set :CFBundleName AegisForge" "$PLIST" 2>/dev/null || true
# Stamp the real version (PyInstaller leaves it 0.0.0) from macmon.__version__,
# BEFORE codesign so the signature covers it. Set-or-Add for either plist shape.
VERSION="$("$PY" -c 'import macmon; print(macmon.__version__)' 2>/dev/null || echo 0.0.0)"
for key in CFBundleShortVersionString CFBundleVersion; do
  /usr/libexec/PlistBuddy -c "Set :$key $VERSION" "$PLIST" 2>/dev/null \
    || /usr/libexec/PlistBuddy -c "Add :$key string $VERSION" "$PLIST" 2>/dev/null || true
done

# 5. Ad-hoc codesign (no Apple Dev ID here; enough to launch locally).
say "Ad-hoc codesign"
# A failure here is fatal: step 3b changed the bundle after PyInstaller signed
# it, and Apple Silicon refuses to launch a bundle whose signature is broken.
codesign --force --deep --sign - --identifier "$BUNDLE_ID" "$APP"

say "Built: $APP"
say "Launch: open '$APP'   (a native AegisForge window opens)"

if [ "${1:-}" = "--dmg" ]; then
  say "Packaging .dmg"
  rm -f "dist/$APP_NAME.dmg"
  hdiutil create -volname "$APP_NAME" -srcfolder "$APP" -ov -format UDZO "dist/$APP_NAME.dmg" >/dev/null
  say "Built: dist/$APP_NAME.dmg"
fi
