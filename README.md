# rheem-econet-ble

Read-only Bluetooth logger for Rheem and Ruud Endeavor HVAC equipment with EcoNet Bluetooth. It reads the same live status the Rheem/Ruud contractor app shows (operating mode, blower airflow and RPM, static pressure, gas valve stages, flame, safety switches, thermostat calls, temperatures) and logs it to SQLite and, optionally, to Home Assistant over MQTT.

Developed against an RGEAYC (Endeavor Line Classic Plus / Achiever Plus) packaged gas/electric unit on a Raspberry Pi Zero W.

> **Read-only by design.** The logger only sends EcoNet READ (`0x1E`) frames and checks this before every write. It never changes equipment settings.

## Features

- Decodes Rheem's EcoNet frame protocol over Bluetooth Low Energy ([protocol notes](docs/PROTOCOL.md))
- One-shot reads, periodic polling, or a persistent connection with automatic reconnect
- Logs every reading to SQLite
- Publishes to MQTT with Home Assistant discovery: the unit appears as one device with a sensor per reading
- Runs as a systemd service on a Raspberry Pi

## Hardware

- Rheem or Ruud equipment with EcoNet Bluetooth (the contractor app connects to it over Bluetooth; it advertises as `EcoNet-…`)
- A Linux computer with Bluetooth LE within range of the unit. Any Raspberry Pi from the Pi 3 and Zero W onward has it built in. On a Pi Zero W, Wi-Fi and Bluetooth share one radio, so expect occasional reconnects.

## Quick start (Raspberry Pi OS)

```bash
git clone https://github.com/<you>/rheem-econet-ble.git
cd rheem-econet-ble

# 1. Pair once (finds the unit, pairs, and trusts it)
./pair.sh                     # or: ./pair.sh XX:XX:XX:XX:XX:XX

# 2. Test a single read
python3 -m venv ~/rheem-ble && ~/rheem-ble/bin/pip install -r requirements.txt
~/rheem-ble/bin/python rheem_ble_logger.py --address XX:XX:XX:XX:XX:XX --once

# 3. Install as a service
./install.sh XX:XX:XX:XX:XX:XX [mqtt-host]
journalctl -u rheem-ble-logger -f
```

Pairing on a Raspberry Pi has a couple of quirks; see [docs/PAIRING.md](docs/PAIRING.md) if `pair.sh` reports a failure.

## Usage

```
rheem_ble_logger.py --address ADDR --discover      # list GATT services
rheem_ble_logger.py --address ADDR --once          # one read, print JSON
rheem_ble_logger.py --address ADDR --interval 60   # connect, read, disconnect every 60 s
rheem_ble_logger.py --address ADDR --persistent --interval 30 --mqtt-host 192.168.1.10
```

| Option | Default | Purpose |
|---|---|---|
| `--address` | required | Unit's Bluetooth address |
| `--persistent` | off | Stay connected between reads. The phone app can't connect while the logger is running. |
| `--interval` | 60 | Seconds between reads |
| `--db` | `hvac.sqlite` | SQLite file (table `readings`: `ts`, JSON `data`) |
| `--mqtt-host` / `--mqtt-port` | none / 1883 | MQTT broker; enables MQTT |
| `--mqtt-user` | `MQTT_USER` env | MQTT username; the password comes from the `MQTT_PASSWORD` environment variable |
| `--mqtt-topic` | `hvac/rheem` | State topic (JSON payload, retained) |
| `--device-id` | `rheem_econet` | Unique ID for Home Assistant entities |
| `--device-name` / `--model` / `--serial` | | Shown on the Home Assistant device page |
| `--no-discovery` | off | Don't publish Home Assistant discovery configs |

Without `--persistent`, the logger disconnects after each read so the phone app can still connect.

## Home Assistant

Run the Mosquitto broker add-on, create a Home Assistant user for the logger, and start the logger with `--mqtt-host` and that login. The unit then appears under **Settings → Devices & services → MQTT**. See [docs/HOME_ASSISTANT.md](docs/HOME_ASSISTANT.md).

## Readings

| Key | Meaning |
|---|---|
| `HVACMODE` | Operating mode (e.g. `Off`, `Lo_Furn`) |
| `GASSTATE` | Furnace state (e.g. `IDLE`, `HEATING`) |
| `CFM_CMND`, `CFM_CURR` | Commanded and measured blower airflow (CFM) |
| `RPM_CURR` | Blower speed |
| `STATIC_P` | External static pressure (inches of water) |
| `STG1DRIV`, `STG2DRIV` | Low and high gas valve stages |
| `FLAMEPRS`, `STRENGT2` | Flame present, flame strength |
| `INDSTATE`, `INDUCELP`, `INDUCEHP` | Inducer state and pressure switches |
| `ROLL_OUT`, `HTEXOTMP` | Rollout and main limit switches |
| `Y1DISCIN` … `W2DISCIN`, `G_DISCIN` | Thermostat calls |
| `AUX1_DIN`, `AUX2_DIN` | Auxiliary inputs |
| `RAT_TEMP`, `SAT_TEMP`, `OAT_TEMP`, `TEMPSUCT` | Return, supply, outdoor and suction-line temperatures (°F) |
| `PRES_SUC`, `TEMP_SST`, `EXACTUAL`, `EXVSUPER` | Refrigerant circuit: suction pressure, saturated suction temperature, EXV position and superheat |
| `ALARMS` | Active alarm count |

A temperature input with no sensor connected reads −40 °F; the logger reports it as `null`.

## Development

```bash
pip install pytest
pytest
```

The tests check frame building, CRC and value decoding against frames captured from real equipment, and don't need Bluetooth hardware.

## Disclaimer

This project is not affiliated with or endorsed by Rheem Manufacturing Company. Rheem, Ruud, EcoNet and Endeavor are trademarks of their owners. Use at your own risk, and don't use it while a technician is servicing the equipment.

## License

MIT. See [LICENSE](LICENSE).
