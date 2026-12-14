#!/bin/sh
# One-time Linux setup: Python dependencies and serial-port permissions.
# Requires sudo for the udev rule; safe to re-run.
set -eu

if command -v apt-get >/dev/null 2>&1; then
    sudo apt-get install -y python3-pil python3-serial
else
    echo "Install Pillow and pyserial with your package manager." >&2
fi

RULE=/etc/udev/rules.d/70-agent-screen-monitor.rules
sudo tee "$RULE" >/dev/null <<'RULE_EOF'
# MSU2_MINI programmable USB screen (CH32x035, 1a86:fe0c)
SUBSYSTEM=="tty", ATTRS{idVendor}=="1a86", ATTRS{idProduct}=="fe0c", MODE="0660", GROUP="dialout", TAG+="uaccess"
RULE_EOF
sudo udevadm control --reload-rules
sudo udevadm trigger --subsystem-match=tty

echo "Unplug/replug the screen, then verify with:"
echo "  python3 -m serial.tools.list_ports"
