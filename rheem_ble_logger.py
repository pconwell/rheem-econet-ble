#!/usr/bin/env python3
"""
rheem-econet-ble: read-only Bluetooth logger for Rheem/Ruud Endeavor HVAC
equipment with EcoNet Bluetooth (developed against an RGEAYC packaged
gas/electric unit).

The unit speaks Rheem's EcoNet frame protocol tunneled over BLE:
  - write frames (Write Without Response) to the vendor write characteristic
  - responses arrive as notifications on the vendor notify characteristic
  - frame = dst(5) src(5) len(1) 00 00 cmd(1) data(len) crc16-ARC(2, little-endian)
  - cmd 0x1E = READ (request), 0x06 = response
See docs/PROTOCOL.md for details.

This program ONLY sends READ (0x1E) frames. It never writes settings.

Pair the unit once before first use (see docs/PAIRING.md or pair.sh).

Usage:
  rheem_ble_logger.py --address XX:XX:XX:XX:XX:XX --discover
  rheem_ble_logger.py --address XX:XX:XX:XX:XX:XX --once
  rheem_ble_logger.py --address XX:XX:XX:XX:XX:XX --interval 60 --db hvac.sqlite
  rheem_ble_logger.py --address XX:XX:XX:XX:XX:XX --persistent --interval 30 \\
      --db hvac.sqlite --mqtt-host 192.168.1.10

MQTT / Home Assistant: pass --mqtt-host (and --mqtt-user, or MQTT_USER) and
put the password in the MQTT_PASSWORD environment variable. The logger then
publishes Home Assistant discovery configs, so the unit appears as a device
with one sensor per reading. Use --no-discovery to turn that off.

The unit accepts one BLE connection at a time. By default the logger
disconnects between polls so the phone app can still connect. With
--persistent it stays connected (reconnecting automatically after drops), and
the phone app cannot connect until the logger is stopped. Stop the logger
while a technician is servicing the unit.
"""
import argparse
import asyncio
import json
import os
import sqlite3
import struct
import sys
import time

__version__ = "0.1.0"

# Addresses observed in the capture (app -> unit).
UNIT_ADDR = bytes.fromhex("800001c000")
APP_ADDR = bytes.fromhex("8000030000")
CMD_READ = 0x1E
CMD_RESPONSE = 0x06

# Objects the Rheem app reads on its status screen, in the app's order.
OBJECTS = [
    "HVACMODE", "CFM_CMND", "CFM_CURR", "RPM_CURR",
    "ALARMS",   "ROLL_OUT", "HTEXOTMP", "FLAMEPRS", "STRENGT2",
    "STG1DRIV", "STG2DRIV", "INDUCEHP", "GASSTATE", "INDSTATE", "INDUCELP",
    "EXACTUAL", "EXVSUPER", "Y1DISCIN", "Y2DISCIN", "W1DISCIN", "W2DISCIN",
    "AUX1_DIN", "AUX2_DIN", "PRES_SUC", "G_DISCIN", "TEMPSUCT", "TEMP_SST",
    "RAT_TEMP", "OAT_TEMP", "STATIC_P", "SAT_TEMP",
]
# Temperature inputs report -40.0 when no sensor is connected.
OPEN_SENSOR = -40.0


def crc16_arc(data: bytes) -> int:
    crc = 0
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


def build_read(names, dst=UNIT_ADDR, src=APP_ADDR) -> bytes:
    """Build a READ frame for up to 2 object names (the app sends pairs)."""
    for n in names:
        if not 1 <= len(n) <= 8:
            raise ValueError(f"object name must be 1-8 chars: {n!r}")
    # Shorter names are padded with NULs to 8 bytes (e.g. "ALARMS\0\0").
    data = bytes([len(names), 0x01, 0x00, 0x00]) + b"\x00\x00".join(
        n.encode("ascii").ljust(8, b"\x00") for n in names)
    frame = dst + src + bytes([len(data), 0x00, 0x00, CMD_READ]) + data
    return frame + crc16_arc(frame).to_bytes(2, "little")


def parse_frame(frame: bytes):
    """Return (dst, src, cmd, data) after checking length and CRC."""
    if len(frame) < 16:
        raise ValueError("frame too short")
    ln = frame[10]
    if len(frame) != 14 + ln + 2:
        raise ValueError(f"length mismatch: header {ln}, frame {len(frame)}")
    if crc16_arc(frame[:-2]) != int.from_bytes(frame[-2:], "little"):
        raise ValueError("bad CRC")
    return frame[0:5], frame[5:10], frame[13], frame[14:-2]


def parse_values(data: bytes):
    """Decode the value list in a response frame."""
    vals, i = [], 0
    while i < len(data):
        ln, typ = data[i], data[i + 1]
        chunk = data[i + 2:i + 1 + ln]
        if typ == 0x80:                       # float32, big-endian
            vals.append(struct.unpack(">f", chunk[2:6])[0])
        elif typ == 0x82:                     # enum: index + label
            sl = chunk[3]
            vals.append({"index": chunk[2],
                         "label": chunk[4:4 + sl].decode("ascii", "replace").strip()})
        elif typ == 0x81:                     # text
            vals.append(chunk[2:].split(b"\x00")[0].decode("ascii", "replace").strip())
        elif typ == 0x00 and len(chunk) >= 5:  # float with limits: value, max, min
            vals.append(struct.unpack(">f", chunk[1:5])[0])
        else:
            vals.append({"raw_type": typ, "raw": chunk.hex()})
        i += 1 + ln
    return vals


def flatten(name, value):
    if isinstance(value, dict) and "label" in value:
        return value["label"]
    if isinstance(value, float):
        if name.endswith("TEMP") or name == "TEMPSUCT":
            if abs(value - OPEN_SENSOR) < 0.01:
                return None                   # sensor not connected
        return round(value, 3)
    return value


async def discover(address):
    from bleak import BleakClient
    async with BleakClient(address) as c:
        for svc in c.services:
            print("SERVICE", svc.uuid)
            for ch in svc.characteristics:
                print(f"  CHAR {ch.uuid} handle=0x{ch.handle:04x} {ch.properties}")


def pick_chars(client):
    """Find the vendor write (no response) and notify characteristics."""
    write_ch = notify_ch = None
    for svc in client.services:
        if svc.uuid.startswith("0000180") or svc.uuid.startswith("00001801"):
            continue                          # generic access/attribute services
        for ch in svc.characteristics:
            if "write-without-response" in ch.properties and write_ch is None:
                write_ch = ch
            if "notify" in ch.properties and notify_ch is None:
                notify_ch = ch
    if not write_ch or not notify_ch:
        raise RuntimeError("could not find vendor characteristics; run --discover")
    return write_ch, notify_ch


async def read_all(client, write_ch, queue, timeout=3.0):
    """Read every object over an open connection. Returns a dict."""
    results = {}
    for k in range(0, len(OBJECTS), 2):
        names = OBJECTS[k:k + 2]
        frame = build_read(names)
        assert frame[13] == CMD_READ          # read-only guard
        while not queue.empty():              # drop any stale notifications
            queue.get_nowait()
        await client.write_gatt_char(write_ch, frame, response=False)
        try:
            resp = await asyncio.wait_for(queue.get(), timeout)
            _, src, cmd, data = parse_frame(resp)
            if cmd != CMD_RESPONSE or src != UNIT_ADDR:
                continue
            for n, v in zip(names, parse_values(data)):
                results[n] = flatten(n, v)
        except (asyncio.TimeoutError, ValueError) as e:
            print(f"warn: {names}: {e}", file=sys.stderr)
    return results


async def poll_once(address, timeout=3.0):
    from bleak import BleakClient
    async with BleakClient(address) as client:
        write_ch, notify_ch = pick_chars(client)
        queue: asyncio.Queue = asyncio.Queue()
        await client.start_notify(notify_ch, lambda _h, d: queue.put_nowait(bytes(d)))
        results = await read_all(client, write_ch, queue, timeout)
        await client.stop_notify(notify_ch)
    return results


async def run_persistent(address, interval, record):
    """Stay connected and read every `interval` seconds; reconnect on drops."""
    from bleak import BleakClient
    backoff = 5.0
    while True:
        disconnected = asyncio.Event()
        try:
            async with BleakClient(
                    address, disconnected_callback=lambda _c: disconnected.set()) as client:
                write_ch, notify_ch = pick_chars(client)
                queue: asyncio.Queue = asyncio.Queue()
                await client.start_notify(
                    notify_ch, lambda _h, d: queue.put_nowait(bytes(d)))
                print("connected", file=sys.stderr, flush=True)
                backoff = 5.0
                empty_reads = 0
                while not disconnected.is_set():
                    t = time.time()
                    r = await read_all(client, write_ch, queue)
                    if r:
                        record(t, r)
                        empty_reads = 0
                    else:
                        # Connected but no answers: the link is likely dead
                        # without BlueZ noticing. Drop it and reconnect.
                        empty_reads += 1
                        if empty_reads >= 3:
                            print("no responses; forcing reconnect",
                                  file=sys.stderr, flush=True)
                            break
                    try:
                        await asyncio.wait_for(
                            disconnected.wait(),
                            max(0.5, interval - (time.time() - t)))
                    except asyncio.TimeoutError:
                        pass
        except Exception as e:                # keep running through BLE hiccups
            print(f"connection error: {e}", file=sys.stderr, flush=True)
        print(f"disconnected; retrying in {backoff:.0f}s", file=sys.stderr, flush=True)
        await asyncio.sleep(backoff)
        backoff = min(backoff * 2, 120.0)


# Home Assistant entity metadata: key -> (friendly name, unit, device_class)
HA_SENSORS = {
    "HVACMODE": ("Mode", None, None),
    "GASSTATE": ("Gas state", None, None),
    "CFM_CMND": ("Airflow commanded", "CFM", None),
    "CFM_CURR": ("Airflow", "CFM", None),
    "RPM_CURR": ("Blower speed", "rpm", None),
    "STATIC_P": ("Static pressure", "inH2O", None),
    "RAT_TEMP": ("Return air temperature", "°F", "temperature"),
    "SAT_TEMP": ("Supply air temperature", "°F", "temperature"),
    "OAT_TEMP": ("Outdoor temperature", "°F", "temperature"),
    "TEMPSUCT": ("Suction line temperature", "°F", "temperature"),
    "TEMP_SST": ("Saturated suction temperature", "°F", None),
    "PRES_SUC": ("Suction pressure", "psia", None),
    "EXACTUAL": ("EXV position", "%", None),
    "EXVSUPER": ("EXV superheat", "°F", None),
    "ALARMS": ("Active alarms", None, None),
    "STG1DRIV": ("Gas valve low stage", None, None),
    "STG2DRIV": ("Gas valve high stage", None, None),
    "FLAMEPRS": ("Flame", None, None),
    "STRENGT2": ("Flame strength", None, None),
    "INDSTATE": ("Inducer", None, None),
    "INDUCELP": ("Inducer low pressure switch", None, None),
    "INDUCEHP": ("Inducer high pressure switch", None, None),
    "ROLL_OUT": ("Rollout switch", None, None),
    "HTEXOTMP": ("Main limit switch", None, None),
    "Y1DISCIN": ("Call: cool stage 1", None, None),
    "Y2DISCIN": ("Call: cool stage 2", None, None),
    "W1DISCIN": ("Call: heat stage 1", None, None),
    "W2DISCIN": ("Call: heat stage 2", None, None),
    "G_DISCIN": ("Call: fan", None, None),
    "AUX1_DIN": ("Aux input 1", None, None),
    "AUX2_DIN": ("Aux input 2", None, None),
}


def ha_discovery(state_topic, device_id, prefix="homeassistant",
                 name="Rheem HVAC unit", model=None, serial=None):
    """Yield (topic, config) pairs for Home Assistant MQTT discovery."""
    device = {"identifiers": [device_id], "name": name, "manufacturer": "Rheem"}
    if model:
        device["model"] = model
    if serial:
        device["serial_number"] = serial
    for key, (name, unit, dclass) in HA_SENSORS.items():
        cfg = {
            "name": name,
            "unique_id": f"{device_id}_{key.lower()}",
            "state_topic": state_topic,
            # Missing or null values render as None, which HA shows as unknown.
            "value_template": "{{ value_json.get('%s') }}" % key,
            "device": device,
        }
        if unit:
            cfg["unit_of_measurement"] = unit
            cfg["state_class"] = "measurement"
        if dclass:
            cfg["device_class"] = dclass
        yield f"{prefix}/sensor/{device_id}/{key.lower()}/config", cfg


def open_db(path):
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE IF NOT EXISTS readings (ts REAL, data TEXT)")
    return db


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--address", required=True, help="unit Bluetooth address")
    ap.add_argument("--discover", action="store_true",
                    help="list the unit's GATT services and exit")
    ap.add_argument("--once", action="store_true",
                    help="read once, print JSON and exit")
    ap.add_argument("--interval", type=float, default=60.0,
                    help="seconds between reads (default 60)")
    ap.add_argument("--persistent", action="store_true",
                    help="stay connected between reads (phone app is locked out)")
    ap.add_argument("--db", default="hvac.sqlite", help="SQLite file for readings")
    ap.add_argument("--mqtt-host", help="MQTT broker host (enables MQTT)")
    ap.add_argument("--mqtt-port", type=int, default=1883)
    ap.add_argument("--mqtt-user", help="or set MQTT_USER; password via MQTT_PASSWORD")
    ap.add_argument("--mqtt-topic", default="hvac/rheem", help="state topic")
    ap.add_argument("--device-id", default="rheem_econet",
                    help="unique id used for Home Assistant entities")
    ap.add_argument("--device-name", default="Rheem HVAC unit",
                    help="device name shown in Home Assistant")
    ap.add_argument("--model", help="model number shown in Home Assistant")
    ap.add_argument("--serial", help="serial number shown in Home Assistant")
    ap.add_argument("--version", action="version", version=__version__)
    ap.add_argument("--discovery-prefix", default="homeassistant")
    ap.add_argument("--no-discovery", action="store_true",
                    help="don't publish Home Assistant MQTT discovery configs")
    a = ap.parse_args()

    if a.discover:
        await discover(a.address)
        return
    if a.once:
        print(json.dumps(await poll_once(a.address), indent=2))
        return

    db = open_db(a.db)
    mqttc = None
    if a.mqtt_host:
        import paho.mqtt.client as mqtt
        mqttc = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                            client_id=f"rheem-ble-{a.device_id}")
        user = a.mqtt_user or os.environ.get("MQTT_USER")
        password = os.environ.get("MQTT_PASSWORD")
        if user:
            mqttc.username_pw_set(user, password)

        def on_connect(client, _userdata, _flags, reason_code, _props):
            if reason_code.is_failure:
                print(f"mqtt connect failed: {reason_code}", file=sys.stderr, flush=True)
                return
            print("mqtt connected", file=sys.stderr, flush=True)
            if not a.no_discovery:
                for topic, cfg in ha_discovery(
                        a.mqtt_topic, a.device_id, a.discovery_prefix,
                        a.device_name, a.model, a.serial):
                    client.publish(topic, json.dumps(cfg), retain=True)

        mqttc.on_connect = on_connect
        mqttc.reconnect_delay_set(min_delay=1, max_delay=60)
        mqttc.connect_async(a.mqtt_host, a.mqtt_port)   # retries in background
        mqttc.loop_start()

    def record(t, r):
        payload = json.dumps({"ts": t, **r})
        db.execute("INSERT INTO readings VALUES (?, ?)", (t, payload))
        db.commit()
        if mqttc:
            mqttc.publish(a.mqtt_topic, payload, retain=True)
        print(payload, flush=True)

    if a.persistent:
        await run_persistent(a.address, a.interval, record)
        return

    while True:
        t = time.time()
        try:
            record(t, await poll_once(a.address))
        except Exception as e:                # keep running through BLE hiccups
            print(f"poll failed: {e}", file=sys.stderr, flush=True)
        await asyncio.sleep(max(1.0, a.interval - (time.time() - t)))


if __name__ == "__main__":
    asyncio.run(main())
