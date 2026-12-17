#!/usr/bin/env bash
# Install rheem-econet-ble as a systemd service for the current user.
# Usage: ./install.sh XX:XX:XX:XX:XX:XX [mqtt-host] [interval-seconds]
set -euo pipefail

addr="${1:?usage: ./install.sh <unit-bluetooth-address> [mqtt-host] [interval]}"
mqtt_host="${2:-}"
interval="${3:-30}"

if [[ ! "$addr" =~ ^([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}$ ]]; then
    echo "Not a Bluetooth address: $addr" >&2
    exit 1
fi

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
user="$(id -un)"
home="$HOME"
venv="$home/rheem-ble"
app="$home/rheem-ble/rheem_ble_logger.py"
envfile="$home/.config/rheem-ble-logger.env"
service=/etc/systemd/system/rheem-ble-logger.service

echo "==> Installing system packages"
sudo apt-get update -q
sudo apt-get install -y -q python3-venv bluez

echo "==> Creating virtual environment in $venv (slow on a Pi Zero)"
python3 -m venv "$venv"
"$venv/bin/pip" install -q --upgrade pip
"$venv/bin/pip" install -q -r "$here/requirements.txt"
install -m 755 "$here/rheem_ble_logger.py" "$app"

args="--address $addr --persistent --interval $interval --db $home/rheem-ble/hvac.sqlite"
if [[ -n "$mqtt_host" ]]; then
    args="$args --mqtt-host $mqtt_host"
    if [[ ! -f "$envfile" ]]; then
        mkdir -p "$(dirname "$envfile")"
        install -m 600 "$here/systemd/rheem-ble-logger.env.example" "$envfile"
        echo "==> Created $envfile: add your MQTT username and password"
    fi
fi

echo "==> Writing $service"
sed -e "s|@USER@|$user|g" \
    -e "s|@PYTHON@|$venv/bin/python|g" \
    -e "s|@APP@|$app|g" \
    -e "s|@ENVFILE@|$envfile|g" \
    -e "s|@ARGS@|$args|g" \
    "$here/systemd/rheem-ble-logger.service.in" | sudo tee "$service" >/dev/null

sudo systemctl daemon-reload
sudo systemctl enable rheem-ble-logger >/dev/null

if [[ -n "$mqtt_host" ]] && grep -q "change-me" "$envfile"; then
    echo
    echo "Edit $envfile, then start the service:"
    echo "  sudo systemctl start rheem-ble-logger"
else
    sudo systemctl restart rheem-ble-logger
    echo
    echo "Started. Follow the log with: journalctl -u rheem-ble-logger -f"
fi
