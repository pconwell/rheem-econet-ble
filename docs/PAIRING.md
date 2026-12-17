# Pairing on Linux / Raspberry Pi

The unit requires an encrypted, bonded connection (LE Secure Connections, Just Works). There's no passkey, but BlueZ still asks an agent to approve the pairing, and that's where most failures come from.

## Recommended: `pair.sh`

```bash
./pair.sh                      # scans and picks the first EcoNet-* device
./pair.sh XX:XX:XX:XX:XX:XX    # or give the address
```

The script scans for 15 seconds, then runs one `bluetoothctl` session with an agent registered, pairs, and trusts the device. Close the phone app first, since the unit accepts one connection at a time.

## Manual steps

```bash
bluetoothctl --timeout 15 scan le        # short scan; note the EcoNet-* address
bluetoothctl                             # then, at the prompt:
  agent NoInputNoOutput
  default-agent
  pairable on
  pair XX:XX:XX:XX:XX:XX                 # answer "yes" if asked to confirm
  trust XX:XX:XX:XX:XX:XX
  quit
```

Don't run `scan on` inside an interactive session on a Pi Zero W. Continuous scanning ties up the shared Wi-Fi/Bluetooth radio and can make SSH almost unusable.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `Failed to pair: org.bluez.Error.AuthenticationFailed`, and `btmon` shows `Pairing Failed: Numeric comparison failed` with `No agent available` | No agent answered the confirmation. `bluetoothctl --agent … pair` as a one-off command doesn't keep its agent alive. Pair inside an interactive session (above) or use `pair.sh`. |
| `btmgmt info` doesn't list `bondable` in current settings | Run `bluetoothctl pairable on` (or `sudo btmgmt bondable on`). |
| `ConnectionAttemptFailed` after several failures | The unit may be ignoring the host temporarily. Wait a few minutes or power-cycle the unit, then retry. |
| `failed to discover services, device disconnected` on the first `--once` | Often a one-off on the first connection after pairing. Retry. |
| Frequent disconnects | Move the Pi closer, and lengthen the supervision timeout in `/etc/bluetooth/main.conf` (below). |

To see why pairing or a connection fails:

```bash
sudo btmon -w /tmp/pair.btsnoop      # in a second shell
# reproduce the problem, then Ctrl+C
btmon -r /tmp/pair.btsnoop | grep -i -A6 "SMP\|Disconnect Complete"
```

### Longer supervision timeout

The default LE supervision timeout BlueZ requests can be as short as 420 ms, which a busy shared radio can miss. Add this to `/etc/bluetooth/main.conf`:

```ini
[LE]
MinConnectionInterval=24
MaxConnectionInterval=40
ConnectionSupervisionTimeout=600
```

Then run `sudo systemctl restart bluetooth`.
