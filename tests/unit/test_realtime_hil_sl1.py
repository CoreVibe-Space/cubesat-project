"""SL1 integration tests for GroundStationLink in realtime_hil (#32/#34)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(
    0,
    os.path.join(
        os.path.dirname(__file__), "..", "..", "ground-station", "simulation", "cubesat-sim"
    ),
)
sys.path.insert(
    0,
    os.path.join(os.path.dirname(__file__), "..", "..", "ground-station", "hil", "cubesat-hil"),
)

import realtime_hil
import secure_link as sl
import sl1_keystore as ks


@pytest.fixture(autouse=True)
def _no_arduino_delay(monkeypatch):
    monkeypatch.setattr(realtime_hil, "SL1_ARDUINO_BOOT_DELAY_S", 0.0)
    monkeypatch.setattr(realtime_hil, "SL1_BRIDGE_SETTLE_S", 0.0)


class FakeSerial:
    def __init__(self) -> None:
        self.is_open = True
        self.rx = bytearray()
        self.tx = bytearray()

    @property
    def in_waiting(self) -> int:
        return len(self.rx)

    def read(self, n: int) -> bytes:
        data = bytes(self.rx[:n])
        del self.rx[:n]
        return data

    def write(self, data: bytes) -> int:
        self.tx.extend(data)
        return len(data)

    def close(self) -> None:
        self.is_open = False

    def flush(self) -> None:
        pass


def _make_keystore(tmp_path: Path) -> tuple[Path, Path, ks.Keystore]:
    bundle = ks.normalize_bundle(
        {
            "sat_id": "obc-01",
            "protocol": "sl1",
            "key_id": 1,
            "psk_hex": bytes(range(32)).hex(),
        }
    )
    store = ks.Keystore.from_bundle(bundle)
    keystore_path = tmp_path / "keystore.json"
    store.save(keystore_path)
    state_path = tmp_path / "sl1_state.json"
    return keystore_path, state_path, store


def _make_telemetry_payload(battery_mv: int = 3933) -> bytes:
    fields = [
        123456,
        1798562041,
        3,
        0,
        0,
        16,
        280,
        492,
        51000,
        int(-34.780464 * 1e7),
        int(-58.287979 * 1e7),
        15,
        1,
        5,
        4684,
        17,
        80,
        battery_mv,
        348,
        0,
        0,
        46,
        36,
        -224,
        2,
        -137,
        0,
        0,
        0,
        0x1F,
    ]
    packed = sl._TLM_STRUCT.pack(*fields, 0)
    body = packed[:63]
    return body + bytes([sl._crc8_maxim(body)])


def _make_downlink_frame(
    plaintext: bytes,
    *,
    msg_type: int = sl.MSG_TELEMETRY,
    boot_id: int = 8,
    seq: int = 1,
    key_id: int = 1,
    sport: int = 10,
    dport: int = 10,
    key_down: bytes | None = None,
) -> bytes:
    if key_down is None:
        _, key_down = ks.derive_sl1_keys(bytes(range(32)))
    header = (
        bytes([sl.SL1_VERSION, msg_type, key_id, 0])
        + boot_id.to_bytes(4, "big")
        + seq.to_bytes(8, "big")
    )
    nonce = header[4:16]
    aad = header + bytes([sl.OBC_ADDRESS, sl.GS_ADDRESS, sport, dport])
    sealed = sl.chacha20_poly1305_encrypt(key_down, nonce, aad, plaintext)
    envelope = header + sealed
    csp = sl.encode_csp_packet(sl.OBC_ADDRESS, sl.GS_ADDRESS, sport, dport, envelope)
    return sl.encode_kiss_frame(csp)


def _make_link(tmp_path: Path, **kwargs):
    keystore_path, state_path, store = _make_keystore(tmp_path)
    link = realtime_hil.GroundStationLink(
        port="/dev/null",
        sl1_keystore=str(keystore_path),
        sl1_state=str(state_path),
        **kwargs,
    )
    link._ser = FakeSerial()
    return link, link._ser, store


class TestGroundStationLinkSL1:
    def test_start_initializes_session_and_sends_bridge(self, tmp_path):
        link, ser, store = _make_link(tmp_path)
        link.start()
        assert link._sl1_session is not None
        assert link._sl1_session.tx_boot_id == 1
        assert bytes(ser.tx).startswith(b"BRIDGE\r\n")

    def test_direct_mode_does_not_send_bridge(self, tmp_path):
        link, ser, _ = _make_link(tmp_path, sl1_bridge=False)
        link.start()
        assert link._sl1_session is not None
        assert len(ser.tx) == 0

    def test_receives_sl1_telemetry_into_realtime_data(self, tmp_path):
        link, ser, _ = _make_link(tmp_path)
        link.start()
        payload = _make_telemetry_payload(3933)
        ser.rx.extend(_make_downlink_frame(payload, boot_id=8, seq=1))
        data = link.get_latest()
        assert data is not None and data.received
        assert data.battery_mv == 3933
        assert data.voltage == 4684
        assert data.current == 17
        assert data.power == 80
        assert data.mode == 3
        assert data.gps_valid is True
        assert data.gps_satellites == 5
        assert data.gps_lat == pytest.approx(-34.780464)
        assert data.attitude_rad[2] == pytest.approx(1.6)
        assert data.obc_battery_soc == pytest.approx(realtime_hil.lipo_1s_soc_percent(3933) / 100.0)
        assert data.battery_soc == data.obc_battery_soc

    def test_sends_sl1_commands_and_decodes_csp(self, tmp_path):
        link, ser, store = _make_link(tmp_path)
        link.start()
        ser.tx.clear()

        assert link.send_command("STATUS") is True
        assert link.send_command("MODE=NOMINAL") is True
        assert link.send_command("ECHO HELLO") is True
        assert link.send_command("LOG 5") is True
        assert link.send_command("REBOOT") is True

        frames = sl.KissDecoder().feed(bytes(ser.tx))
        assert len(frames) == 5
        key_up, _ = ks.derive_sl1_keys(bytes(range(32)))
        expected_plain = [bytes([6]), bytes([3, 3]), b"\x01HELLO", bytes([9, 5]), bytes([2])]
        expected_seqs = [1, 2, 3, 4, 5]
        for frame, plain, seq in zip(frames, expected_plain, expected_seqs):
            pkt = sl.decode_csp_packet(frame)
            assert (pkt.src, pkt.dst, pkt.sport, pkt.dport) == (1, 10, 20, 20)
            env = pkt.payload
            assert env[:4] == bytes([1, sl.MSG_COMMAND, 1, 0])
            assert int.from_bytes(env[4:8], "big") == 1
            assert int.from_bytes(env[8:16], "big") == seq
            nonce = env[4:16]
            aad = env[:16] + bytes([1, 10, 20, 20])
            assert sl.chacha20_poly1305_decrypt(key_up, nonce, aad, env[16:]) == plain

    def test_command_mapper_and_unsupported(self, tmp_path):
        link, _ser, _ = _make_link(tmp_path)
        link.start()
        assert link._sl1_session is not None
        assert link._encode_sl1_command("status") == bytes([6])
        assert link._encode_sl1_command("GPS") == bytes([5])
        assert link._encode_sl1_command("FAULTS") == bytes([7])
        assert link._encode_sl1_command("TELEMETRY_REQ") == bytes([8])
        assert link._encode_sl1_command("DEPLOY") == bytes([13])
        assert link._encode_sl1_command("MODE=4") == bytes([3, 4])
        assert link._encode_sl1_command("MODE SAFE") == bytes([3, 1])
        assert link._encode_sl1_command("RW_TEST 1 0.2") == bytes([26, 1, 20])
        assert link._encode_sl1_command("RW_TEST 3 -0.25") == bytes([26, 3, 0xE7])
        assert link._encode_sl1_command("RW_TEST STOP") == bytes([26, 0, 0])
        assert link._encode_sl1_command(b"\x06") == b"\x06"
        with pytest.raises(ValueError):
            link._encode_sl1_command("RW_TEST 4 0.2")
        with pytest.raises(ValueError):
            link._encode_sl1_command("RW_TEST 1 1.5")
        with pytest.raises(ValueError):
            link._encode_sl1_command("RW_TEST 1")
        assert link.send_command("NOT_A_COMMAND") is False
        assert link.send_command("") is False

    def test_help_lists_sl1_commands_locally(self, tmp_path):
        link, ser, _ = _make_link(tmp_path)
        link.start()
        ser.tx.clear()
        assert link.send_command("HELP") is True
        assert link.send_command("help") is True
        assert bytes(ser.tx) == b""  # answered locally, nothing sent over the air
        responses = link.get_responses()
        assert len(responses) == 2
        assert "STATUS" in responses[0]
        assert "FAULTS" in responses[0]
        assert "MODE=" in responses[0]

    def test_unsupported_command_reports_error(self, tmp_path):
        link, _ser, _ = _make_link(tmp_path)
        link.start()
        assert link.send_command("POWER_TEST") is False
        responses = link.get_responses()
        assert len(responses) == 1
        assert "SL1 error" in responses[0]
        assert "POWER_TEST" in responses[0]
        assert "HELP" in responses[0]

    def test_log_count_out_of_range_rejected(self, tmp_path):
        link, _ser, _ = _make_link(tmp_path)
        link.start()
        assert link._encode_sl1_command("LOG") == bytes([9, 8])
        assert link._encode_sl1_command("LOG 1") == bytes([9, 1])
        assert link._encode_sl1_command("LOG 16") == bytes([9, 16])
        with pytest.raises(ValueError):
            link._encode_sl1_command("LOG 0")
        with pytest.raises(ValueError):
            link._encode_sl1_command("LOG 17")

    def test_help_responses_capped_at_200(self, tmp_path):
        link, _ser, _ = _make_link(tmp_path)
        link.start()
        for _ in range(205):
            link.send_command("HELP")
        assert len(link.get_responses()) == 200

    def test_captures_sl1_command_response(self, tmp_path):
        link, ser, _ = _make_link(tmp_path)
        link.start()
        response_plain = bytes([6, 0, 0, 1, 2, 3])
        ser.rx.extend(
            _make_downlink_frame(
                response_plain,
                msg_type=sl.MSG_RESPONSE,
                boot_id=8,
                seq=2,
                sport=20,
                dport=20,
            )
        )
        assert link.get_latest() is None  # no telemetry yet
        responses = link.get_responses()
        assert responses == [f"[CMD] SL1_RESPONSE {response_plain.hex()}"]

    def test_bad_frames_increment_counters_without_state_change(self, tmp_path):
        link, ser, _ = _make_link(tmp_path)
        link.start()
        good = _make_downlink_frame(_make_telemetry_payload(), boot_id=8, seq=1)
        tampered = bytearray(good)
        tampered[-2] ^= 1  # corrupt tag byte (CSP CRC also changes)
        ser.rx.extend(tampered)
        assert link.get_latest() is None
        assert link._sl1_session is not None
        assert (
            link._sl1_session.auth_failures
            + link._sl1_session.crc_failures
            + link._sl1_session.other_errors
            == 1
        )
        ser.rx.extend(good)
        data = link.get_latest()
        assert data is not None and data.battery_mv == 3933

    def test_invalid_keystore_fails_closed(self, tmp_path):
        link = realtime_hil.GroundStationLink(
            port="/dev/null",
            sl1_keystore=str(tmp_path / "missing.json"),
            sl1_state=str(tmp_path / "state.json"),
        )
        ser = FakeSerial()
        link._ser = ser
        link.start()
        assert link._sl1_session is None
        assert link._sl1_error is not None
        assert link.send_command("STATUS") is False
        assert link.get_latest() is None
        assert bytes(ser.tx) == b""

    def test_legacy_mode_unchanged_without_sl1_args(self):
        link = realtime_hil.GroundStationLink("/dev/ttyUSB0")
        assert not link._sl1_configured()
        assert link._sl1_session is None

    def test_cli_parser_sl1_arguments(self):
        parser = realtime_hil.build_parser()
        args = parser.parse_args(
            [
                "--gs",
                "--sl1-keystore",
                "/tmp/ks.json",
                "--sl1-state",
                "/tmp/state.json",
                "--sl1-direct",
            ]
        )
        assert args.sl1_keystore == "/tmp/ks.json"
        assert args.sl1_state == "/tmp/state.json"
        assert args.sl1_direct is True
        defaults = parser.parse_args(["--gs"])
        assert defaults.sl1_keystore is None
        assert defaults.sl1_direct is False
