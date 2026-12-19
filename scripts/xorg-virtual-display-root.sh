#!/usr/bin/env bash
# ROOT REQUIRED — run by hand: sudo scripts/xorg-virtual-display-root.sh
#
# No monitor is plugged into the RTX 2080, so the NVIDIA driver sizes the X
# screen from nothing and lands on 640x480. Every window the secretaria opens is
# clipped to that, which makes Raco in Chrome unusable. This installs an
# xorg.conf.d snippet that tells the driver to pretend a display is attached on
# DFP-0 and to allocate a 1920x1080 virtual screen.
#
# Idempotent: rewrites the same file and only reports a change when the content
# actually differs. Requires an Xorg restart (reboot, or `systemctl restart gdm3`)
# to take effect — that kills the current graphical session, so do it when no
# agent is driving the desktop.
set -euo pipefail

CONF=/etc/X11/xorg.conf.d/10-secretaria-virtual-display.conf
RES="${1:-1920x1080}"

[ "$(id -u)" -eq 0 ] || { echo "must run as root: sudo $0 [WIDTHxHEIGHT]" >&2; exit 1; }

read -r W H <<<"${RES/x/ }"
[[ "$W" =~ ^[0-9]+$ && "$H" =~ ^[0-9]+$ ]] || { echo "bad resolution: $RES (expected e.g. 1920x1080)" >&2; exit 1; }

mkdir -p "$(dirname "$CONF")"
NEW="$(mktemp)"
cat > "$NEW" <<CONFEOF
# Managed by secretaria-upc scripts/xorg-virtual-display-root.sh — do not edit.
# Forces a headless NVIDIA GPU to present a ${W}x${H} screen with no monitor
# attached, so agent-driven windows are not clipped to the 640x480 fallback.
Section "Monitor"
    Identifier     "Monitor0"
    HorizSync       28.0 - 90.0
    VertRefresh     48.0 - 75.0
    Modeline "${W}x${H}" 148.50 ${W} 2008 2052 2200 ${H} 1084 1089 1125 +hsync +vsync
EndSection

Section "Device"
    Identifier     "Device0"
    Driver         "nvidia"
    VendorName     "NVIDIA Corporation"
    Option         "ConnectedMonitor" "DFP-0"
    Option         "CustomEDID"       "DFP-0:/etc/X11/edid-secretaria.bin"
    Option         "IgnoreEDID"       "false"
    Option         "UseDisplayDevice" "DFP-0"
EndSection

Section "Screen"
    Identifier     "Screen0"
    Device         "Device0"
    Monitor        "Monitor0"
    DefaultDepth    24
    SubSection     "Display"
        Depth       24
        Modes      "${W}x${H}"
        Virtual     ${W} ${H}
    EndSubSection
EndSection
CONFEOF

if [ -f "$CONF" ] && cmp -s "$CONF" "$NEW"; then
  echo "already installed and unchanged: $CONF"
  rm -f "$NEW"
  exit 0
fi

install -m 644 "$NEW" "$CONF"
rm -f "$NEW"
echo "installed: $CONF (${W}x${H})"
echo
echo "NOTE: CustomEDID points at /etc/X11/edid-secretaria.bin, which does not exist yet."
echo "      Either drop a real EDID blob there, or delete the CustomEDID/IgnoreEDID"
echo "      lines and rely on ConnectedMonitor + Modeline alone. Try the simpler"
echo "      form first and only add an EDID if the mode is rejected."
echo
echo "Restart Xorg to apply:  systemctl restart gdm3   (kills the current session)"
echo "Then verify:            DISPLAY=:0 xdpyinfo | grep dimensions"
