#!/bin/sh
# One-time Linux setup: Python dependencies and hidraw permissions.
# Requires sudo for the udev rule; safe to re-run.
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)

if command -v apt-get >/dev/null 2>&1; then
    sudo apt-get install -y python3-hid
else
    echo "Install hidapi for Python (package name varies by distribution)." >&2
fi

RULE=/etc/udev/rules.d/70-made68-status-light.rules
sudo tee "$RULE" >/dev/null <<'RULE_EOF'
# MADE68 PRO/PRO+ raw HID lighting interface (usage_page 0xFF60, usage 0x61)
# hidraw node for the hidraw backend, USB node for the libusb backend
SUBSYSTEM=="hidraw", ATTRS{idVendor}=="0416", ATTRS{idProduct}=="0110", TAG+="uaccess"
SUBSYSTEM=="usb", ATTRS{idVendor}=="0416", ATTRS{idProduct}=="0110", TAG+="uaccess"
RULE_EOF
sudo udevadm control --reload-rules
sudo udevadm trigger --subsystem-match=hidraw
sudo udevadm trigger --subsystem-match=usb

echo "Unplug/replug the keyboard, then verify with:"
echo "  python3 -c \"import sys; sys.path.insert(0, '$ROOT'); from made68hid import find_raw_path; print(find_raw_path())\""
