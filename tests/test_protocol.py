"""Protocol tests using frames captured from an RGEAYC packaged unit."""
import json

import pytest

import rheem_ble_logger as L

# Request the Rheem app sent for HVACMODE + CFM_CMND.
REQ_HVACMODE_CFM = bytes.fromhex(
    "800001c0008000030000160000"
    "1e0201000048564143 4d4f4445000043464d5f434d4e44"
    "8664"
)

# Request with a short, NUL-padded name (CDPRTNUM + ALARMS).
REQ_ALARMS = bytes.fromhex(
    "800001c0008000030000160000"
    "1e0201000043445052544e554d0000414c41524d530000"
    "181a"
)

# Response: HVACMODE = Lo_Furn (index 2), CFM_CMND = 647.0
RESP_HVACMODE_CFM = bytes.fromhex(
    "8000030000800001c000150000"
    "06" "0c82000002074c6f5f4675726e" "078000004421c000"
    "f8bf"
)

# Response: RAT_TEMP = 93.488, OAT_TEMP = -40.0 (no sensor)
RESP_RAT_OAT = bytes.fromhex(
    "8000030000800001c000100000"
    "06" "0780000042bafa06" "07800000c2200000"
    "d677"
)


def test_crc16_arc_check_value():
    # Standard CRC-16/ARC check value for "123456789"
    assert L.crc16_arc(b"123456789") == 0xBB3D


@pytest.mark.parametrize("frame,names", [
    (REQ_HVACMODE_CFM, ["HVACMODE", "CFM_CMND"]),
    (REQ_ALARMS, ["CDPRTNUM", "ALARMS"]),
])
def test_build_read_matches_capture(frame, names):
    assert L.build_read(names) == frame


def test_build_read_is_read_command():
    assert L.build_read(["HVACMODE"])[13] == L.CMD_READ


def test_build_read_rejects_bad_names():
    with pytest.raises(ValueError):
        L.build_read(["TOOLONGNAME"])
    with pytest.raises(ValueError):
        L.build_read([""])


def test_all_objects_build():
    for k in range(0, len(L.OBJECTS), 2):
        frame = L.build_read(L.OBJECTS[k:k + 2])
        L.parse_frame(frame)  # length and CRC are self-consistent


def test_parse_response_enum_and_float():
    dst, src, cmd, data = L.parse_frame(RESP_HVACMODE_CFM)
    assert cmd == L.CMD_RESPONSE
    assert src == L.UNIT_ADDR and dst == L.APP_ADDR
    mode, cfm = L.parse_values(data)
    assert mode == {"index": 2, "label": "Lo_Furn"}
    assert cfm == pytest.approx(647.0)
    assert L.flatten("HVACMODE", mode) == "Lo_Furn"


def test_open_temperature_sensor_is_none():
    _, _, _, data = L.parse_frame(RESP_RAT_OAT)
    rat, oat = L.parse_values(data)
    assert L.flatten("RAT_TEMP", rat) == pytest.approx(93.488, abs=1e-3)
    assert L.flatten("OAT_TEMP", oat) is None


def test_float_with_limits_type():
    # type 0x00: pad + value, max, min (SAT_TEMP with no sensor)
    data = bytes([0x0E, 0x00]) + bytes.fromhex("00c2200000437a0000c2200000")
    (value,) = L.parse_values(data)
    assert value == pytest.approx(-40.0)
    assert L.flatten("SAT_TEMP", value) is None


def test_parse_frame_rejects_bad_crc():
    bad = RESP_HVACMODE_CFM[:-1] + bytes([RESP_HVACMODE_CFM[-1] ^ 0xFF])
    with pytest.raises(ValueError, match="CRC"):
        L.parse_frame(bad)


def test_parse_frame_rejects_bad_length():
    with pytest.raises(ValueError):
        L.parse_frame(RESP_HVACMODE_CFM[:-3])


def test_discovery_configs():
    configs = list(L.ha_discovery("hvac/rheem", "test_unit",
                                  model="M", serial="S"))
    assert len(configs) == len(L.HA_SENSORS)
    ids = [cfg["unique_id"] for _, cfg in configs]
    assert len(ids) == len(set(ids))
    topic, cfg = configs[0]
    assert topic.startswith("homeassistant/sensor/test_unit/")
    assert cfg["device"]["model"] == "M"
    assert cfg["device"]["serial_number"] == "S"
    json.dumps(cfg)


def test_discovery_omits_unset_model_and_serial():
    _, cfg = next(L.ha_discovery("hvac/rheem", "test_unit"))
    assert "model" not in cfg["device"]
    assert "serial_number" not in cfg["device"]
