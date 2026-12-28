#!/bin/bash
# build_dmg.sh -- Build macmon.app and package into a DMG
set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR"  # all relative paths (icon generation, dist/) resolve from here
APP_NAME="macmon"
APP_BUNDLE="$SCRIPT_DIR/dist/${APP_NAME}.app"
DMG_NAME="${APP_NAME}.dmg"
DMG_PATH="$SCRIPT_DIR/dist/${DMG_NAME}"
DMG_VOLUME="macmon Installer"
VERSION="$(sed -n 's/^__version__ = "\([^"]*\)".*/\1/p' macmon.py)"
[ -n "$VERSION" ] || { echo "cannot read __version__ from macmon.py"; exit 1; }
ICON_SIZE=128

GREEN='\033[0;32m'
CYAN='\033[0;36m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
NC='\033[0m'

echo -e "${CYAN}"
echo "  __  __    _    ____ __  __  ___  _   _ "
echo " |  \/  |  / \  / ___|  \/  |/ _ \| \ | |"
echo " | |\/| | / _ \| |   | |\/| | | | |  \| |"
echo " | |  | |/ ___ \ |___| |  | | |_| | |\  |"
echo " |_|  |_/_/   \_\____|_|  |_|\___/|_| \_|"
echo ""
echo " Building macmon.app + DMG"
echo -e "${NC}"

# ── Cleanup ─────────────────────────────────────────────────────────────
echo -e "${CYAN}Cleaning previous builds...${NC}"
# Only what this script builds: dist/ also holds AegisForge.app and its DMG.
rm -rf "$APP_BUNDLE" "$DMG_PATH" "$SCRIPT_DIR/dist/dmg_staging"
mkdir -p "$SCRIPT_DIR/dist"

# ── Create .app bundle structure ────────────────────────────────────────
echo -e "${CYAN}Creating app bundle...${NC}"
mkdir -p "$APP_BUNDLE/Contents/MacOS"
mkdir -p "$APP_BUNDLE/Contents/Resources"

# ── Info.plist ──────────────────────────────────────────────────────────
cat > "$APP_BUNDLE/Contents/Info.plist" << PLIST_EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleName</key>
    <string>macmon</string>
    <key>CFBundleDisplayName</key>
    <string>macmon</string>
    <key>CFBundleIdentifier</key>
    <string>com.macmon.app</string>
    <key>CFBundleVersion</key>
    <string>$VERSION</string>
    <key>CFBundleShortVersionString</key>
    <string>$VERSION</string>
    <key>CFBundleExecutable</key>
    <string>macmon-launcher</string>
    <key>CFBundleIconFile</key>
    <string>macmon</string>
    <key>CFBundlePackageType</key>
    <string>APPL</string>
    <key>LSMinimumSystemVersion</key>
    <string>12.0</string>
    <key>NSHighResolutionCapable</key>
    <true/>
    <key>LSUIElement</key>
    <false/>
</dict>
</plist>
PLIST_EOF

# ── Launcher script ────────────────────────────────────────────────────
# This opens Terminal.app and runs macmon dashboard
cat > "$APP_BUNDLE/Contents/MacOS/macmon-launcher" << 'LAUNCHER_EOF'
#!/bin/bash
# macmon.app launcher -- opens Terminal with macmon dashboard

MACMON_DIR="$HOME/.macmon"
VENV_PYTHON="$MACMON_DIR/venv/bin/python"

# Find macmon.py: check ~/.macmon/app/macmon.py (install.sh layout), then legacy paths
if [ -f "$MACMON_DIR/app/macmon.py" ]; then
    MACMON_SCRIPT="$MACMON_DIR/app/macmon.py"
elif [ -f "$MACMON_DIR/macmon.py" ]; then
    MACMON_SCRIPT="$MACMON_DIR/macmon.py"
elif [ -f "/usr/local/share/macmon/macmon.py" ]; then
    MACMON_SCRIPT="/usr/local/share/macmon/macmon.py"
else
    # Fallback: try the wrapper
    if command -v macmon &>/dev/null; then
        osascript -e 'tell application "Terminal" to do script "macmon; exit"'
        exit 0
    fi
    osascript -e 'display dialog "macmon is not installed yet.\n\nInstall it with:\n  git clone https://github.com/SoCloseSociety/AegisForge && cd AegisForge && bash install.sh" with title "macmon" buttons {"OK"} default button "OK" with icon caution'
    exit 1
fi

# Check venv exists
if [ ! -f "$VENV_PYTHON" ]; then
    osascript -e 'display dialog "macmon venv not found.\n\nRun install.sh to set up the environment." with title "macmon" buttons {"OK"} default button "OK" with icon caution'
    exit 1
fi

# Open Terminal with macmon dashboard
osascript << APPLE_EOF
tell application "Terminal"
    activate
    set targetTab to do script "clear && '$VENV_PYTHON' '$MACMON_SCRIPT' dashboard; exit"
    set custom title of targetTab to "macmon"
end tell
APPLE_EOF
LAUNCHER_EOF

chmod +x "$APP_BUNDLE/Contents/MacOS/macmon-launcher"

# ── App icon ───────────────────────────────────────────────────
# One icon everywhere: scripts/make_icons.py draws it, this only copies it.
cp "$SCRIPT_DIR/assets/aegisforge.icns" "$APP_BUNDLE/Contents/Resources/macmon.icns"

# ── Create DMG ──────────────────────────────────────────────────────────
echo -e "${CYAN}Creating DMG...${NC}"

# Create a temporary directory for DMG contents
DMG_STAGING="$SCRIPT_DIR/dist/dmg_staging"
mkdir -p "$DMG_STAGING"

# Copy app bundle
cp -R "$APP_BUNDLE" "$DMG_STAGING/"

# Create a symlink to Applications for drag-and-drop install
ln -s /Applications "$DMG_STAGING/Applications"

# Create a README in the DMG
cat > "$DMG_STAGING/README.txt" << 'README_EOF'
macmon - Mac Developer Monitor + System Cleaner
================================================

FIRST TIME SETUP:
1. Open Terminal
2. cd to the macmon source directory
3. Run: bash install.sh

THEN:
- Drag macmon.app to Applications (or just double-click it)
- Or use the CLI: macmon

The app opens a Terminal window with the macmon dashboard.
Every command is available via the CLI.

Commands: macmon --help
README_EOF

# Build DMG using hdiutil
hdiutil create \
    -volname "$DMG_VOLUME" \
    -srcfolder "$DMG_STAGING" \
    -ov \
    -format UDZO \
    -imagekey zlib-level=9 \
    "$DMG_PATH"

# Cleanup staging
rm -rf "$DMG_STAGING"

# ── Done ────────────────────────────────────────────────────────────────
echo ""
echo -e "${GREEN}========================================${NC}"
echo -e "${GREEN} Build complete!${NC}"
echo -e "${GREEN}========================================${NC}"
echo ""
echo -e "  App:  ${CYAN}$APP_BUNDLE${NC}"
echo -e "  DMG:  ${CYAN}$DMG_PATH${NC}"
echo ""

DMG_SIZE=$(du -h "$DMG_PATH" | cut -f1)
echo -e "  Size: ${CYAN}${DMG_SIZE}${NC}"
echo ""
echo -e "${YELLOW}Note: Run install.sh first if not already done.${NC}"
echo -e "${YELLOW}The .app opens macmon dashboard in Terminal.${NC}"
echo ""
echo -e "${GREEN}To install: open dist/macmon.dmg and drag to Applications${NC}"
