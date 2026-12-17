# EcoNet over Bluetooth: protocol notes

Rheem Endeavor equipment exposes its EcoNet control network over Bluetooth Low Energy. These notes come from Android Bluetooth HCI captures of the Rheem/Ruud contractor app talking to an RGEAYC packaged gas/electric unit.

## Link layer

- **Advertising name:** `EcoNet-<type>-<serial>`, e.g. `EcoNet-PKG-…` for a packaged unit. The unit uses a random static address.
- **Security:** right after connecting, the unit sends an SMP Security Request with `Bonding, No MITM, SC` (0x09). Pairing is LE Secure Connections with Just Works: no passkey, but the host still has to approve the pairing. All traffic is encrypted with the bonded keys.
- **GATT (observed handles):**

  | Handle | Use |
  |---|---|
  | `0x0010` | Vendor characteristic: the app writes request frames with Write Without Response |
  | `0x0012` | Vendor characteristic: responses arrive as notifications |
  | `0x0013` | CCCD for `0x0012`; the app writes `01 00` to enable notifications |

  Handles can differ between units and firmware. The logger finds the vendor write-without-response and notify characteristics by their properties rather than by handle.
- **MTU:** the app negotiated 517. Every observed frame fits in a single notification.
- The unit accepts one central at a time.

## Frame format

```
dst(5) src(5) len(1) 00 00 cmd(1) data(len) crc(2)
```

| Field | Notes |
|---|---|
| `dst`, `src` | 5-byte EcoNet addresses. Observed: unit `80 00 01 C0 00`, app `80 00 03 00 00`. |
| `len` | Length of `data` |
| `00 00` | Constant in all observed frames |
| `cmd` | `0x1E` = READ request, `0x06` = response |
| `crc` | CRC-16/ARC (poly 0xA001 reflected, init 0) over everything before it, little-endian |

This matches the wired EcoNet framing used by the [esphome-econet](https://github.com/esphome-econet/esphome-econet) project.

## READ request

```
data = count(1) 01 00 00 name1(8) [00 00 name2(8)]
```

Object names are 8 ASCII bytes, NUL-padded when shorter (`ALARMS\0\0`). The app always requests one or two objects per frame.

Example, reading `HVACMODE` and `CFM_CMND`:

```
80 00 01 c0 00  80 00 03 00 00  16  00 00  1e
02 01 00 00  48 56 41 43 4d 4f 44 45  00 00  43 46 4d 5f 43 4d 4e 44
86 64
```

## Response values

The response `data` is a list of values in request order. Each value is `len(1) type(1) body(len-1)`:

| Type | Body | Meaning |
|---|---|---|
| `0x80` | `00 00` + float32 BE | Number |
| `0x82` | `00 00` + index(1) + strlen(1) + text | Enumerated value: index and label (`02` `Lo_Furn`) |
| `0x81` | `00 00` + NUL-terminated text | Text, e.g. part numbers |
| `0x00` | `00` + 3 × float32 BE | Number with limits: value, max, min (seen for `SAT_TEMP`) |

Temperature inputs with nothing connected read −40.0.

Example response for `HVACMODE`, `CFM_CMND` (`Lo_Furn`, 647.0):

```
80 00 03 00 00  80 00 01 c0 00  15  00 00  06
0c 82 00 00 02 07 4c 6f 5f 46 75 72 6e
07 80 00 00 44 21 c0 00
f8 bf
```

## Objects read by the app's status screen

`HVACMODE CFM_CMND CFM_CURR RPM_CURR SW_VERSN SERIAL_N CDPRTNUM ALARMS WATRTRIP MDPRTNUM ROLL_OUT HTEXOTMP FLAMEPRS STRENGT2 STG1DRIV STG2DRIV INDUCEHP GASSTATE INDSTATE INDUCELP EXACTUAL EXVSUPER Y1DISCIN Y2DISCIN W1DISCIN W2DISCIN AUX1_DIN AUX2_DIN PRES_SUC G_DISCIN TEMPSUCT TEMP_SST RAT_TEMP OAT_TEMP STATIC_P SAT_TEMP`

The app also queries `SW_VERSN` at the Bluetooth module's own address (`80 00 03 00 00`), which returns the module firmware version (`RH-BLE1-…`).

## Capturing your own traffic

1. On Android, enable Developer options → **Bluetooth HCI snoop log** → **Enabled** (not "Filtered"), then toggle Bluetooth off and on.
2. Use the app's status screen for a minute.
3. `adb bugreport out.zip`, then open `FS/data/misc/bluetooth/logs/btsnoop_hci.log` in Wireshark and filter on `btatt`.
4. Turn the snoop log off afterwards.
