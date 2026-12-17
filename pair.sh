#!/usr/bin/env bash
# Pair and trust a Rheem/Ruud EcoNet Bluetooth unit with BlueZ.
# Usage: ./pair.sh [XX:XX:XX:XX:XX:XX]
set -euo pipefail

addr="${1:-}"

echo "Scanning for 15 seconds (close the phone app first)..."
bluetoothctl --timeout 15 scan le >/dev/null

if [[ -z "$addr" ]]; then
    match="$(bluetoothctl devices | grep -i ' EcoNet-' | head -n1 || true)"
    if [[ -z "$match" ]]; then
        echo "No EcoNet-* device found. Move closer or pass the address." >&2
        exit 1
    fi
    addr="$(awk '{print $2}' <<<"$match")"
    echo "Found: ${match#Device }"
fi

if [[ ! "$addr" =~ ^([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}$ ]]; then
    echo "Not a Bluetooth address: $addr" >&2
    exit 1
fi

# One interactive session so the agent stays registered while pairing.
# The unit uses Just Works pairing, so the agent auto-approves; "yes" answers
# a confirmation prompt if BlueZ shows one.
output="$(
    {
        echo "agent NoInputNoOutput"
        echo "default-agent"
        echo "pairable on"
        echo "pair $addr"
        sleep 12
        echo "yes"
        sleep 3
        echo "trust $addr"
        sleep 2
        echo "quit"
    } | bluetoothctl 2>&1
)"

if grep -q "Pairing successful\|AlreadyExists" <<<"$output"; then
    echo "Paired and trusted $addr"
    echo "Test with: python3 rheem_ble_logger.py --address $addr --once"
else
    echo "Pairing did not succeed. bluetoothctl output:" >&2
    grep -i "pair\|fail\|error\|trust" <<<"$output" >&2 || true
    echo "See docs/PAIRING.md for troubleshooting." >&2
    exit 1
fi
