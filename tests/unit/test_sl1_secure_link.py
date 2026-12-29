"""Tests for ground-station SL1 protocol over CSP/KISS (#32)."""

from __future__ import annotations

import json
import os
import stat
import struct
import sys
from pathlib import Path

import pytest

sys.path.insert(
    0,
    os.path.join(os.path.dirname(__file__), "..", "..", "ground-station", "hil", "cubesat-hil"),
)

import secure_link as sl
import sl1_keystore as ks
from protocol_hc12 import lipo_1s_soc_percent

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "secure_link_v1.json"


def _load_vector() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _bundle(psks: dict | None = None):
    return ks.normalize_bundle(
        {
            "sat_id": "obc-01",
            "protocol": "sl1",
            "key_id": 1,
            "psk_hex": bytes(range(32)).hex(),
        }
    )


def _session(tmp_path: Path) -> sl.SecureLinkSession:
    store = ks.Keystore.from_bundle(_bundle())
    return sl.SecureLinkSession(store, tmp_path / "state.json")


def _make_downlink_envelope(
    vec: dict,
    *,
    msg_type: int,
    boot_id: int,
    seq: int,
    plaintext: bytes,
    key_down: bytes,
    key_id: int = 1,
    src: int = 10,
    dst: int = 1,
    sport: int = 10,
    dport: int = 10,
) -> bytes:
    env = sl.SecureLinkSession._build_envelope(
        msg_type=msg_type,
        key_id=key_id,
        boot_id=boot_id,
        seq=seq,
        src=src,
        dst=dst,
        sport=sport,
        dport=dport,
        key=key_down,
        plaintext=plaintext,
    )
    return env


class TestCryptoVectors:
    def test_rfc8439_aead_vector(self):
        key = bytes.fromhex("808182838485868788898a8b8c8d8e8f909192939495969798999a9b9c9d9e9f")
        nonce = bytes.fromhex("070000004041424344454647")
        aad = bytes.fromhex("50515253c0c1c2c3c4c5c6c7")
        plain = (
            b"Ladies and Gentlemen of the class of '99: If I could offer you only one tip "
            b"for the future, sunscreen would be it."
        )
        expected_ct = bytes.fromhex(
            "d31a8d34648e60db7b86afbc53ef7ec2a4aded51296e08fea9e2b5a736ee62d6"
            "3dbea45e8ca9671282fafb69da92728b1a71de0a9e060b2905d6a5b67ecd3b36"
            "92ddbd7f2d778b8c9803aee328091b58fab324e4fad675945585808b4831d7bc"
            "3ff4def08e4b7a9de576d26586cec64b6116"
        )
        expected_tag = bytes.fromhex("1ae10b594f09e26a7e902ecbd0600691")
        sealed = sl.chacha20_poly1305_encrypt(key, nonce, aad, plain)
        assert sealed[:-16] == expected_ct
        assert sealed[-16:] == expected_tag
        assert sl.chacha20_poly1305_decrypt(key, nonce, aad, sealed) == plain
        tampered = sealed[:-1] + bytes([sealed[-1] ^ 1])
        with pytest.raises(sl.AuthenticationError):
            sl.chacha20_poly1305_decrypt(key, nonce, aad, tampered)

    def test_crc32c_known_value(self):
        assert sl.crc32c(b"123456789") == 0xE3069283

    def test_shared_vector_keys(self):
        vec = _load_vector()
        key_up, key_down = ks.derive_sl1_keys(bytes.fromhex(vec["keys"]["psk_hex"]))
        assert key_up.hex() == vec["keys"]["key_up_hex"]
        assert key_down.hex() == vec["keys"]["key_down_hex"]


class TestCspAndKiss:
    def test_csp_header_roundtrip(self):
        pkt = sl.encode_csp_packet(10, 1, 10, 10, b"hello")
        decoded = sl.decode_csp_packet(pkt)
        assert (decoded.src, decoded.dst, decoded.sport, decoded.dport) == (10, 1, 10, 10)
        assert (decoded.prio, decoded.flags, decoded.payload) == (0, 0, b"hello")

    def test_csp_payload_only_crc_accepted(self):
        # OBC TX computes CRC over payload only when CSP_21 is not defined.
        header = sl.encode_csp_header(10, 1, 10, 10)
        payload = b"payload"
        frame = header + payload + struct.pack(">I", sl.crc32c(payload))
        decoded = sl.decode_csp_packet(frame)
        assert decoded.payload == payload

    def test_csp_crc_mismatch_rejected(self):
        pkt = bytearray(sl.encode_csp_packet(1, 10, 20, 20, b"abc"))
        pkt[-1] ^= 1
        with pytest.raises(sl.MalformedFrameError):
            sl.decode_csp_packet(bytes(pkt))

    def test_kiss_encode_decode_escapes_and_streaming(self):
        raw = bytes([0xC0, 0x00, 0xDB, 0x11, 0xC0])
        frame = sl.encode_kiss_frame(raw)
        assert frame[0] == sl.KISS_FEND and frame[1] == sl.KISS_TNC_DATA
        assert frame[-1] == sl.KISS_FEND
        assert sl.KISS_FESC in frame  # escaped FEND present

        dec = sl.KissDecoder()
        out = []
        for chunk in (frame[:3], frame[3:7], frame[7:]):
            out.extend(dec.feed(chunk))
        assert out == [raw]

    def test_kiss_back_to_back_and_garbage(self):
        a = sl.encode_kiss_frame(b"first")
        b = sl.encode_kiss_frame(b"second")
        dec = sl.KissDecoder()
        assert dec.feed(b"noise" + a + b) == [b"first", b"second"]


class TestSecureLinkSession:
    def test_command_matches_shared_vector(self, tmp_path):
        vec = _load_vector()
        session = _session(tmp_path)
        assert session.tx_boot_id == 1
        kiss_frame = session.encode_command_kiss(b"\x03\x03")
        assert kiss_frame[0] == 0xC0 and kiss_frame[-1] == 0xC0
        csp = sl.KissDecoder().feed(kiss_frame)
        assert len(csp) == 1
        packet = sl.decode_csp_packet(csp[0])
        assert (packet.src, packet.dst, packet.sport, packet.dport) == (1, 10, 20, 20)
        expected = vec["vectors"][1]
        assert packet.payload == bytes.fromhex(
            expected["header_hex"] + expected["authenticated_ciphertext_hex"]
        )

    def test_telemetry_and_response_shared_vectors(self, tmp_path):
        vec = _load_vector()
        session = _session(tmp_path)
        tlm_vec, resp_vec = vec["vectors"][0], vec["vectors"][2]
        tlm_env = bytes.fromhex(tlm_vec["header_hex"] + tlm_vec["authenticated_ciphertext_hex"])
        tlm_csp = sl.encode_csp_packet(10, 1, 10, 10, tlm_env)
        msg = session.decode_csp_downlink(tlm_csp)
        assert msg.msg_type == sl.MSG_TELEMETRY
        assert msg.plaintext == bytes(range(64))

        resp_env = bytes.fromhex(resp_vec["header_hex"] + resp_vec["authenticated_ciphertext_hex"])
        resp_csp = sl.encode_csp_packet(10, 1, 20, 20, resp_env)
        msg2 = session.decode_csp_downlink(resp_csp)
        assert msg2.msg_type == sl.MSG_RESPONSE
        assert msg2.plaintext == b"\x03\x00"
        assert msg2.seq == 2

        with pytest.raises(sl.ReplayError):
            session.decode_csp_downlink(tlm_csp)

    def test_replay_boot_id_and_sequence_ordering(self, tmp_path):
        vec = _load_vector()
        session = _session(tmp_path)
        key_up, key_down = ks.derive_sl1_keys(bytes.fromhex(vec["keys"]["psk_hex"]))
        plain = b"\x03\x03"

        def downlink(boot_id: int, seq: int, key_id: int = 1) -> bytes:
            env = _make_downlink_envelope(
                vec,
                msg_type=sl.MSG_TELEMETRY,
                boot_id=boot_id,
                seq=seq,
                plaintext=plain,
                key_down=key_down,
                key_id=key_id,
            )
            return sl.encode_csp_packet(10, 1, 10, 10, env)

        assert session.decode_csp_downlink(downlink(1, 1)).seq == 1
        with pytest.raises(sl.ReplayError):
            session.decode_csp_downlink(downlink(1, 1))
        assert session.decode_csp_downlink(downlink(1, 5)).seq == 5  # gap accepted
        with pytest.raises(sl.ReplayError):
            session.decode_csp_downlink(downlink(1, 4))
        assert session.decode_csp_downlink(downlink(2, 1)).boot_id == 2
        with pytest.raises(sl.ReplayError):
            session.decode_csp_downlink(downlink(1, 99))  # older boot_id
        with pytest.raises(sl.ReplayError):
            session.decode_csp_downlink(downlink(2, 1))

    def test_tampered_wrong_key_and_binding_errors(self, tmp_path):
        vec = _load_vector()
        session = _session(tmp_path)
        tlm_vec = vec["vectors"][0]
        env = bytearray(
            bytes.fromhex(tlm_vec["header_hex"] + tlm_vec["authenticated_ciphertext_hex"])
        )

        tampered = bytearray(env)
        tampered[-1] ^= 1
        with pytest.raises(sl.AuthenticationError):
            session.decode_csp_downlink(sl.encode_csp_packet(10, 1, 10, 10, bytes(tampered)))

        # Wrong CSP binding for telemetry type
        with pytest.raises(sl.MalformedFrameError):
            session.decode_csp_downlink(sl.encode_csp_packet(10, 1, 20, 20, bytes(env)))
        with pytest.raises(sl.MalformedFrameError):
            session.decode_csp_downlink(sl.encode_csp_packet(1, 10, 10, 10, bytes(env)))

        # Unknown key_id / version / flags
        bad_key = bytearray(env)
        bad_key[2] = 9
        with pytest.raises(sl.MalformedFrameError):
            session.decode_csp_downlink(sl.encode_csp_packet(10, 1, 10, 10, bytes(bad_key)))
        bad_version = bytearray(env)
        bad_version[0] = 2
        with pytest.raises(sl.MalformedFrameError):
            session.decode_csp_downlink(sl.encode_csp_packet(10, 1, 10, 10, bytes(bad_version)))
        bad_flags = bytearray(env)
        bad_flags[3] = 1
        with pytest.raises(sl.MalformedFrameError):
            session.decode_csp_downlink(sl.encode_csp_packet(10, 1, 10, 10, bytes(bad_flags)))

        # Wrong key material (different PSK, same key_id)
        other = ks.Keystore.from_bundle(
            ks.normalize_bundle(
                {
                    "sat_id": "obc-01",
                    "protocol": "sl1",
                    "key_id": 1,
                    "psk_hex": bytes(range(32, 64)).hex(),
                }
            )
        )
        other_session = sl.SecureLinkSession(other, tmp_path / "other-state.json")
        with pytest.raises(sl.AuthenticationError):
            other_session.decode_csp_downlink(sl.encode_csp_packet(10, 1, 10, 10, bytes(env)))

    def test_state_persists_boot_id_and_replay_across_restarts(self, tmp_path):
        vec = _load_vector()
        state_path = tmp_path / "state.json"
        store = ks.Keystore.from_bundle(_bundle())
        s1 = sl.SecureLinkSession(store, state_path)
        assert s1.tx_boot_id == 1
        assert stat.S_IMODE(state_path.stat().st_mode) == 0o600
        tlm_vec = vec["vectors"][0]
        env = bytes.fromhex(tlm_vec["header_hex"] + tlm_vec["authenticated_ciphertext_hex"])
        s1.decode_csp_downlink(sl.encode_csp_packet(10, 1, 10, 10, env))

        s2 = sl.SecureLinkSession(store, state_path)
        assert s2.tx_boot_id == 2
        assert s2._received[1] == (1, 1)
        with pytest.raises(sl.ReplayError):
            s2.decode_csp_downlink(sl.encode_csp_packet(10, 1, 10, 10, env))

    def test_state_path_inside_repo_rejected(self, tmp_path):
        repo_root = Path(__file__).resolve().parents[2]
        store = ks.Keystore.from_bundle(_bundle())
        with pytest.raises(ks.KeystoreError):
            sl.SecureLinkSession(store, repo_root / "sl1_state.json")

    def test_feed_bytes_counters_and_kiss_frames(self, tmp_path):
        vec = _load_vector()
        session = _session(tmp_path)
        tlm_vec, resp_vec = vec["vectors"][0], vec["vectors"][2]
        tlm_env = bytes.fromhex(tlm_vec["header_hex"] + tlm_vec["authenticated_ciphertext_hex"])
        tlm = sl.encode_kiss_frame(sl.encode_csp_packet(10, 1, 10, 10, tlm_env))
        # Valid CSP CRC but tampered SL1 tag -> authentication failure.
        bad_env = bytearray(tlm_env)
        bad_env[-1] ^= 1
        bad_auth = sl.encode_kiss_frame(sl.encode_csp_packet(10, 1, 10, 10, bytes(bad_env)))
        # Corrupt byte inside KISS frame -> CSP CRC failure.
        bad_crc = bytearray(tlm)
        bad_crc[-2] ^= 1
        resp = sl.encode_kiss_frame(
            sl.encode_csp_packet(
                10,
                1,
                20,
                20,
                bytes.fromhex(resp_vec["header_hex"] + resp_vec["authenticated_ciphertext_hex"]),
            )
        )
        messages = session.feed_bytes(bytes(bad_crc) + bad_auth + tlm + resp + tlm)
        assert [m.msg_type for m in messages] == [sl.MSG_TELEMETRY, sl.MSG_RESPONSE]
        assert session.auth_failures == 1
        assert session.replay_drops == 1
        assert session.crc_failures == 1
        assert session.other_errors == 0


class TestTelemetryDecode:
    def _make_payload(self, battery_mv: int = 3933) -> bytes:
        fields = [
            123456,  # ts
            1798562041,  # rtc
            3,  # mode
            0,  # roll
            0,  # pitch
            16,  # yaw
            280,  # temp*10
            492,  # humidity*10
            51000,  # lux
            int(-34.780464 * 1e7),  # gps_lat
            int(-58.287979 * 1e7),  # gps_lon
            15,  # gps_alt
            1,  # gps_valid
            5,  # gps_sats
            4684,  # bus_mv
            17,  # bus_ma
            80,  # bus_mw
            battery_mv,  # battery_mv
            348,  # solar_mv
            0,  # solar_ma
            0,  # solar_mw
            46,  # sun_x
            36,  # sun_y
            -224,  # mag_x
            2,  # mag_y
            -137,  # mag_z
            0,  # radiation
            0,  # image_count
            0,  # payload_rail_enabled
            0x1F,  # flags
        ]
        packed = sl._TLM_STRUCT.pack(*fields, 0)
        body = packed[:63]
        crc = sl._crc8_maxim(body)
        return body + bytes([crc])

    def test_decode_dashboard_fields(self):
        payload = self._make_payload()
        assert len(payload) == 64
        data = sl.decode_telemetry_payload(payload)
        assert data["battery_mv"] == 3933
        assert data["vbat_voltage"] == 3.93
        assert data["obc_battery_soc"] == int(round(lipo_1s_soc_percent(3933)))
        assert data["voltage"] == 4684
        assert data["attitude_yaw"] == pytest.approx(1.6)
        assert data["satellites"] == 5
        assert data["gps_valid"] is True
        assert data["temperature"] == pytest.approx(28.0)
        assert data["sun_sensor_x"] == pytest.approx(0.46)

    def test_decode_rejects_bad_length_or_crc(self):
        payload = self._make_payload()
        with pytest.raises(sl.MalformedFrameError):
            sl.decode_telemetry_payload(payload[:-1])
        bad = payload[:-1] + bytes([payload[-1] ^ 1])
        with pytest.raises(sl.MalformedFrameError):
            sl.decode_telemetry_payload(bad)
