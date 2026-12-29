#!/usr/bin/env bash
# The display server and the graphical session go first when the processor or the memory runs short.
# Weights and protections only, no ceiling: an idle machine changes nothing. No service is restarted.
#   sudo bash desktop-first.sh apply | status | undo
set -euo pipefail
D=/etc/systemd/system F=75-aegis-desktop.conf
DM=$(basename "$(readlink -f /etc/systemd/system/display-manager.service)")
[ -n "$DM" ] && [ "$DM" != display-manager.service ] || { echo "no display manager found" >&2; exit 1; }
put() { mkdir -p "$D/$1.d"; printf '# AegisForge desktop-first.sh (undo: desktop-first.sh undo)\n[%s]\n%s\n' "$2" "$3" > "$D/$1.d/$F"; }
case "${1:-status}" in
  apply)
    put "$DM" Service $'CPUWeight=10000\nIOWeight=1000\nMemoryLow=700M'
    put session-.scope Scope $'CPUWeight=2000\nIOWeight=500\nMemoryLow=6G'
    put user.slice Slice 'MemoryLow=6G'
    put user-.slice Slice 'MemoryLow=6G'
    put system.slice Slice 'MemoryLow=1500M'
    systemctl daemon-reload ;;
  undo)
    for u in "$DM" session-.scope user.slice user-.slice system.slice; do rm -f "${D:?}/${u:?}.d/${F:?}"; done
    systemctl daemon-reload ;;
  status) ;;
  *) echo "apply | status | undo" >&2; exit 2 ;;
esac
systemctl show "$DM" -p Id -p CPUWeight -p MemoryLow
