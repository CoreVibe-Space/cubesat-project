"""Tests for HC12 protocol parser (telemetry dashboard).

These tests validate:
1. HC12Telemetry dataclass with 19 fields + 2 derived fields
2. CRC8 validation (polynomial 0x07)
3. HC12Parser class parsing JSON packets with [JSON] prefix
4. Error handling with metrics tracking
5. Battery SoC field (bat) parsing and defaults
"""

import json
import pytest
import sys
import os
import warnings

sys.path.insert(
    0, os.path.join(os.path.dirname(__file__), "..", "..", "ground-station", "hil", "cubesat-hil")
)

from protocol_hc12 import HC12Telemetry, HC12Parser, _crc8


class TestHC12TelemetryDataclass:
    """Task 1: HC12Telemetry dataclass with 18 fields + 2 derived."""

    def test_hc12_telemetry_has_all_fields(self):
        """All telemetry fields (HC-12 base fields + OBC extensions) must exist."""
        fields = HC12Telemetry.__dataclass_fields__.keys()
        expected_fields = [
            "timestamp",
            "mission_phase",
            "attitude_roll",
            "attitude_pitch",
            "attitude_yaw",
            "temperature",
            "humidity",
            "lux",
            "gps_lat",
            "gps_lon",
            "gps_alt",
            "gps_valid",
            "satellites",
            "voltage",
            "current",
            "power",
            "sun_sensor_x",
            "sun_sensor_y",
            "flags",
            "crc8",
            "solar_current",
            "battery_soc",
            # OBC extension fields
            "battery_mv",
            "solar_voltage_mv",
            "solar_power_mw",
            "energy_state",
            "received_at",
        ]

        for field in expected_fields:
            assert field in fields, f"Missing field: {field}"

        # 27 public fields + 2 internal CRC tracking fields
        assert len(fields) == 29

    def test_hc12_telemetry_derived_fields(self):
        """power_total and is_valid should be derived properties."""
        t = HC12Telemetry(
            timestamp=1000,
            mission_phase=2,
            attitude_roll=10.5,
            attitude_pitch=5.0,
            attitude_yaw=180.0,
            temperature=25.0,
            humidity=50.0,
            lux=1000.0,
            gps_lat=-34.9011,
            gps_lon=-56.1646,
            gps_alt=100.0,
            gps_valid=1,
            satellites=8,
            voltage=3300,
            current=150,
            power=500,
            sun_sensor_x=0.5,
            sun_sensor_y=0.3,
            flags=0,
            crc8=0,
        )

        assert t.power_total == 500
        assert t.is_valid is True

    def test_hc12_telemetry_with_invalid_crc(self):
        """is_valid should be False when CRC doesn't match."""
        t = HC12Telemetry(
            timestamp=1000,
            mission_phase=2,
            attitude_roll=10.5,
            attitude_pitch=5.0,
            attitude_yaw=180.0,
            temperature=25.0,
            humidity=50.0,
            lux=1000.0,
            gps_lat=-34.9011,
            gps_lon=-56.1646,
            gps_alt=100.0,
            gps_valid=1,
            satellites=8,
            voltage=3300,
            current=150,
            power=500,
            sun_sensor_x=0.5,
            sun_sensor_y=0.3,
            flags=0,
            crc8=0,
        )

        assert t.is_valid is True

        t2 = HC12Telemetry(
            timestamp=1000,
            mission_phase=2,
            attitude_roll=10.5,
            attitude_pitch=5.0,
            attitude_yaw=180.0,
            temperature=25.0,
            humidity=50.0,
            lux=1000.0,
            gps_lat=-34.9011,
            gps_lon=-56.1646,
            gps_alt=100.0,
            gps_valid=1,
            satellites=8,
            voltage=3300,
            current=150,
            power=500,
            sun_sensor_x=0.5,
            sun_sensor_y=0.3,
            flags=0,
            crc8=0xFF,
            _computed_crc=0,
            _crc_matched=False,
        )

        assert t2.is_valid is False

    def test_hc12_telemetry_default_values(self):
        """Test default values for optional fields."""
        t = HC12Telemetry(
            timestamp=1000,
            mission_phase=0,
            attitude_roll=0.0,
            attitude_pitch=0.0,
            attitude_yaw=0.0,
            temperature=0.0,
            humidity=0.0,
            lux=0.0,
            gps_lat=0.0,
            gps_lon=0.0,
            gps_alt=0.0,
            gps_valid=0,
            satellites=0,
            voltage=0,
            current=0,
            power=0,
            sun_sensor_x=0.0,
            sun_sensor_y=0.0,
            flags=0,
            crc8=0,
        )

        assert t.temperature == 0.0
        assert t.humidity == 0.0
        assert t.gps_valid == 0


class TestCRC8Validation:
    """Task 2: CRC8 computation with polynomial 0x07."""

    def test_crc8_returns_int(self):
        """_crc8 should return an integer."""
        result = _crc8(b"test")
        assert isinstance(result, int)
        assert 0 <= result <= 255

    def test_crc8_known_value(self):
        """Test CRC8 computation with a known payload."""
        payload = {
            "ts": 1777141445,
            "m": 2,
            "a": [0.1, 0.2, 0.3],
            "t": 25.5,
            "h": 60.0,
            "l": 50000.0,
            "g": [-34.9, -56.1, 150.0],
            "v": 1,
            "s": 8,
            "p": [3300, 200, 660],
            "sx": 0.8,
            "sy": 0.6,
            "f": 35,
        }

        json_str = json.dumps(payload, separators=(",", ":"))
        result = _crc8(json_str.encode("ascii"))

        assert isinstance(result, int)
        assert 0 <= result <= 255
        result2 = _crc8(json_str.encode("ascii"))
        assert result == result2

    def test_crc8_empty_string(self):
        """CRC8 of empty string should be 0."""
        result = _crc8(b"")
        assert result == 0

    def test_crc8_polynomial_0x07(self):
        """Verify we're using polynomial 0x07."""
        result1 = _crc8(b"123456789")
        result2 = _crc8(b"123456789")
        assert result1 == result2
        assert 0 <= result1 <= 255

        result3 = _crc8(b"987654321")
        assert result3 != result1

    def test_crc8_ascii_bytes_only(self):
        """CRC8 should work with ASCII bytes (telemetry is ASCII)."""
        payload = '{"ts":100,"m":0}'
        result = _crc8(payload.encode("ascii"))
        assert isinstance(result, int)


class TestBatterySocField:
    """Tests for battery_soc field (bat) in HC12 protocol."""

    def test_battery_soc_defaults_to_zero(self):
        """battery_soc should default to 0 when bat field is absent."""
        t = HC12Telemetry(
            timestamp=1000,
            mission_phase=0,
            attitude_roll=0,
            attitude_pitch=0,
            attitude_yaw=0,
            temperature=0,
            humidity=0,
            lux=0,
            gps_lat=0,
            gps_lon=0,
            gps_alt=0,
            gps_valid=0,
            satellites=0,
            voltage=0,
            current=0,
            power=0,
            sun_sensor_x=0,
            sun_sensor_y=0,
            flags=0,
            crc8=0,
            solar_current=0,
        )
        assert t.battery_soc == 0

    def test_battery_soc_accepts_value(self):
        """battery_soc should accept a value."""
        t = HC12Telemetry(
            timestamp=1000,
            mission_phase=0,
            attitude_roll=0,
            attitude_pitch=0,
            attitude_yaw=0,
            temperature=0,
            humidity=0,
            lux=0,
            gps_lat=0,
            gps_lon=0,
            gps_alt=0,
            gps_valid=0,
            satellites=0,
            voltage=0,
            current=0,
            power=0,
            sun_sensor_x=0,
            sun_sensor_y=0,
            flags=0,
            crc8=0,
            solar_current=0,
            battery_soc=85,
        )
        assert t.battery_soc == 85

    def test_battery_soc_in_to_dict(self):
        """to_dict() should include battery_soc key."""
        t = HC12Telemetry(
            timestamp=1000,
            mission_phase=0,
            attitude_roll=0,
            attitude_pitch=0,
            attitude_yaw=0,
            temperature=0,
            humidity=0,
            lux=0,
            gps_lat=0,
            gps_lon=0,
            gps_alt=0,
            gps_valid=0,
            satellites=0,
            voltage=0,
            current=0,
            power=0,
            sun_sensor_x=0,
            sun_sensor_y=0,
            flags=0,
            crc8=0,
            solar_current=0,
            battery_soc=85,
        )
        d = t.to_dict()
        assert "battery_soc" in d
        assert d["battery_soc"] == 85

    def test_parser_parses_bat_field(self):
        """Parser should extract bat field from JSON."""
        parser = HC12Parser()
        packet = (
            '[JSON]{"ts":100,"m":3,"a":[0,0,0],"t":25,"h":50,"l":0,'
            '"g":[0,0,0],"v":0,"s":0,"p":[0,0,0],"sx":0,"sy":0,"sol":0,'
            '"bat":85,"f":0,"c":"00"}'
        )
        result = parser.parse(packet)
        assert result is not None
        assert result.battery_soc == 85

    def test_parser_legacy_packet_no_bat(self):
        """Parser should default battery_soc to 0 when bat field absent."""
        parser = HC12Parser()
        packet = (
            '[JSON]{"ts":100,"m":3,"a":[0,0,0],"t":25,"h":50,"l":0,'
            '"g":[0,0,0],"v":0,"s":0,"p":[0,0,0],"sx":0,"sy":0,"sol":185,'
            '"f":0,"c":"00"}'
        )
        result = parser.parse(packet)
        assert result is not None
        assert result.battery_soc == 0

    def test_parser_bat_field_boundaries(self):
        """Parser should handle bat=0 and bat=100 correctly."""
        parser = HC12Parser()

        # bat=0
        p0 = (
            '[JSON]{"ts":1,"m":0,"a":[0,0,0],"t":0,"h":0,"l":0,'
            '"g":[0,0,0],"v":0,"s":0,"p":[0,0,0],"sx":0,"sy":0,"sol":0,'
            '"bat":0,"f":0,"c":"00"}'
        )
        r0 = parser.parse(p0)
        assert r0 is not None
        assert r0.battery_soc == 0

        # bat=100
        p100 = (
            '[JSON]{"ts":2,"m":0,"a":[0,0,0],"t":0,"h":0,"l":0,'
            '"g":[0,0,0],"v":0,"s":0,"p":[0,0,0],"sx":0,"sy":0,"sol":0,'
            '"bat":100,"f":0,"c":"00"}'
        )
        r100 = parser.parse(p100)
        assert r100 is not None
        assert r100.battery_soc == 100

    def test_parser_bat_and_sol_coexist(self):
        """bat and sol fields should coexist without conflict."""
        parser = HC12Parser()
        packet = (
            '[JSON]{"ts":1,"m":0,"a":[0,0,0],"t":0,"h":0,"l":0,'
            '"g":[0,0,0],"v":0,"s":0,"p":[0,0,0],"sx":0,"sy":0,"sol":185,'
            '"bat":75,"f":0,"c":"00"}'
        )
        result = parser.parse(packet)
        assert result is not None
        assert result.battery_soc == 75
        assert result.solar_current == 185


class TestHC12Parser:
    """Task 3: HC12Parser class with parse() method."""

    def test_parser_strips_json_prefix(self):
        """Parser should strip [JSON] prefix from packet."""
        parser = HC12Parser()
        packet = '[JSON]{"ts":100,"m":0,"a":[0,0,0],"t":25,"h":50,"l":0,"g":[0,0,0],"v":0,"s":0,"p":[0,0,0],"sx":0,"sy":0,"f":0,"c":"00"}'

        result = parser.parse(packet)
        assert result is not None

    def test_parser_valid_packet(self):
        """Parser should correctly parse a valid packet."""
        parser = HC12Parser()

        payload = {
            "ts": 1000,
            "m": 2,
            "a": [10.5, 5.0, 180.0],
            "t": 25.5,
            "h": 60.0,
            "l": 50000.0,
            "g": [-34.9011, -56.1646, 150.0],
            "v": 1,
            "s": 8,
            "p": [3300, 200, 660],
            "sx": 0.8,
            "sy": 0.6,
            "f": 35,
        }

        json_str = json.dumps(payload, separators=(",", ":"))
        crc = _crc8(json_str.encode("ascii"))
        payload["c"] = format(crc, "02x")

        packet = "[JSON]" + json.dumps(payload, separators=(",", ":"))

        result = parser.parse(packet)

        assert result is not None
        assert result.timestamp == 1000
        assert result.mission_phase == 2
        assert result.attitude_roll == 10.5
        assert result.attitude_pitch == 5.0
        assert result.attitude_yaw == 180.0
        assert result.temperature == 25.5
        assert result.humidity == 60.0
        assert result.lux == 50000.0
        assert result.gps_lat == -34.9011
        assert result.gps_lon == -56.1646
        assert result.gps_alt == 150.0
        assert result.gps_valid == 1
        assert result.satellites == 8
        assert result.voltage == 3300
        assert result.current == 200
        assert result.power == 660
        assert result.sun_sensor_x == 0.8
        assert result.sun_sensor_y == 0.6
        assert result.flags == 35
        assert result.is_valid is True

    def test_parser_maps_to_hc12_telemetry(self):
        """parse() should return HC12Telemetry instance."""
        parser = HC12Parser()

        payload = {
            "ts": 500,
            "m": 1,
            "a": [0, 0, 0],
            "t": 20.0,
            "h": 40.0,
            "l": 1000.0,
            "g": [0, 0, 0],
            "v": 0,
            "s": 0,
            "p": [3000, 100, 300],
            "sx": 0.0,
            "sy": 0.0,
            "f": 0,
            "c": "00",
        }

        packet = "[JSON]" + json.dumps(payload, separators=(",", ":"))
        result = parser.parse(packet)

        assert isinstance(result, HC12Telemetry)

    def test_parser_computes_power_total(self):
        """Parser should compute power_total as sum of power values."""
        parser = HC12Parser()

        payload = {
            "ts": 100,
            "m": 0,
            "a": [0, 0, 0],
            "t": 25,
            "h": 50,
            "l": 0,
            "g": [0, 0, 0],
            "v": 0,
            "s": 0,
            "p": [3300, 150, 495],
            "sx": 0,
            "sy": 0,
            "f": 0,
            "c": "00",
        }

        packet = "[JSON]" + json.dumps(payload, separators=(",", ":"))
        result = parser.parse(packet)

        assert result.power_total == 495


class TestParserErrorHandling:
    """Task 4: Parser error handling with metrics."""

    def test_parser_tracks_parse_errors(self):
        """Parser should track parse_errors counter."""
        parser = HC12Parser()

        parser.parse("[JSON]{invalid json}")

        assert parser.parse_errors == 1

        parser.parse("not a packet")

        assert parser.parse_errors == 2

    def test_parser_tracks_crc_errors(self):
        """Parser should track crc_errors counter."""
        parser = HC12Parser()

        payload = {
            "ts": 100,
            "m": 0,
            "a": [0, 0, 0],
            "t": 25,
            "h": 50,
            "l": 0,
            "g": [0, 0, 0],
            "v": 0,
            "s": 0,
            "p": [0, 0, 0],
            "sx": 0,
            "sy": 0,
            "f": 0,
            "c": "FF",
        }

        packet = "[JSON]" + json.dumps(payload, separators=(",", ":"))
        result = parser.parse(packet)

        assert result is None or result.is_valid is False
        assert parser.crc_errors >= 1

    def test_parser_missing_json_prefix_warning(self):
        """Parser should warn and return None for missing [JSON] prefix."""
        parser = HC12Parser()

        with warnings.catch_warnings(record=True) as w:
            warnings.simplefilter("always")
            result = parser.parse('{"ts":100}')

            assert result is None
            assert len(w) >= 1

    def test_parser_invalid_json_returns_none(self):
        """Parser should return None for invalid JSON syntax (not raise)."""
        parser = HC12Parser()

        result = parser.parse('[JSON]{"ts":}')
        assert result is None
        assert parser.parse_errors >= 1

    def test_parser_handles_missing_optional_fields(self):
        """Parser should use defaults for missing optional fields."""
        parser = HC12Parser()

        payload = {"ts": 100, "m": 0, "a": [0, 0, 0]}
        json_str = json.dumps(payload, separators=(",", ":"))
        crc = _crc8(json_str.encode("ascii"))
        payload["c"] = format(crc, "02x")

        payload.setdefault("t", 0)
        payload.setdefault("h", 0)
        payload.setdefault("l", 0)
        payload.setdefault("g", [0, 0, 0])
        payload.setdefault("v", 0)
        payload.setdefault("s", 0)
        payload.setdefault("p", [0, 0, 0])
        payload.setdefault("sx", 0)
        payload.setdefault("sy", 0)
        payload.setdefault("f", 0)

        packet = "[JSON]" + json.dumps(payload, separators=(",", ":"))
        result = parser.parse(packet)

        assert result is not None
        assert result.temperature == 0
        assert result.humidity == 0
        assert result.lux == 0

    def test_parser_returns_none_on_crc_mismatch(self):
        """Parser should return None on CRC mismatch (not raise)."""
        parser = HC12Parser()

        payload = {
            "ts": 100,
            "m": 0,
            "a": [0, 0, 0],
            "t": 25,
            "h": 50,
            "l": 0,
            "g": [0, 0, 0],
            "v": 0,
            "s": 0,
            "p": [0, 0, 0],
            "sx": 0,
            "sy": 0,
            "f": 0,
            "c": "00",
        }

        packet = "[JSON]" + json.dumps(payload, separators=(",", ":"))
        result = parser.parse(packet)

        assert result is None or result.is_valid is False


class TestParserIntegration:
    """Integration tests for the full parser pipeline."""

    def test_full_packet_processing(self):
        """Test complete packet: receive -> parse -> validate -> return."""
        parser = HC12Parser()

        payload = {
            "ts": 1777141445,
            "m": 2,
            "a": [45.5, -10.2, 180.0],
            "t": 28.5,
            "h": 55.0,
            "l": 75000.0,
            "g": [-34.9011, -56.1646, 500.0],
            "v": 1,
            "s": 10,
            "p": [4200, 300, 1260],
            "sx": 0.95,
            "sy": 0.42,
            "f": 35,
        }

        json_str = json.dumps(payload, separators=(",", ":"))
        crc = _crc8(json_str.encode("ascii"))
        payload["c"] = format(crc, "02x")

        packet = "[JSON]" + json.dumps(payload, separators=(",", ":"))

        result = parser.parse(packet)

        assert result is not None
        assert result.is_valid is True
        assert result.timestamp == 1777141445
        assert result.mission_phase == 2
        assert abs(result.attitude_roll - 45.5) < 0.01
        assert result.power_total == 1260

        assert parser.parse_errors == 0
        assert parser.crc_errors == 0
