#!/bin/bash
# Run as the same Pi user who paired the HUD. Only installation needs sudo.
set -euo pipefail
cd -- "$(dirname -- "$0")"
user=${SUDO_USER:-$(id -un)}
if [[ "$user" == root ]]; then
    echo "Run this installer from your regular Pi account." >&2
    exit 1
fi
if [[ ! -e /dev/spidev0.0 ]]; then
    echo "Enable SPI in sudo raspi-config, reboot the Pi, then run this installer again." >&2
    exit 1
fi
if ! /usr/bin/python3 -c 'import gpiozero, spidev, orbit_pi; orbit_pi.Display().power_on()' || ! command -v openssl >/dev/null; then
    echo "Check Python 3.10+ and install the packages listed in docs/ORBIT.md before trying again." >&2
    exit 1
fi

unit="orbit-hud@$user.service"
sudo install -d -m 0755 /opt/orbit-hud
sudo install -m 0644 orbit_update.py orbit_pi.py hud.py voxel_river.py /opt/orbit-hud/
sudo install -m 0644 orbit-hud@.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable "$unit"
sudo systemctl restart "$unit"
sleep 1
if ! systemctl is-active --quiet "$unit"; then
    echo "Check the startup log with sudo journalctl -u $unit -b" >&2
    exit 1
fi
echo "Orbit HUD enabled for $user. Look for POWER ON, then the clock."
echo "To pair after Wi-Fi connects, run python3 /opt/orbit-hud/orbit_pi.py --pair-code"
