"""Ground-station Secure Link v1 (SL1) over CSP/KISS (Security MVP S2, #32).

Implements the ground-station side of `LucasMed/cubesat-obc`
`docs/protocol/SECURE_LINK_V1.md`:

- pure-Python RFC 8439 ChaCha20-Poly1305 AEAD (no third-party dependency);
- CSP v2 header (6 bytes) + CRC-32C (Castagnoli, matching libcsp) framing;
- KISS framing (0xC0 FEND, 0xDB escape, TNC_DATA 0x00) + stream decoder;
- SL1 envelope encrypt/decrypt with HKDF-SHA-256 directional keys from the
  local ``sl1_keystore`` (key_up GS->OBC, key_down OBC->GS);
- persistent GS boot_id + per-key_id downlink replay state in a 0600 JSON
  state file outside any git work tree; strict ordering accepts
  ``boot_id > last_boot_id`` or ``boot_id == last_boot_id and seq > last_seq``;
- telemetry payload decoder returning dashboard-compatible fields
  (``battery_mv``, ``vbat_voltage``, ``obc_battery_soc``, etc.).

Secrets are never logged; counters (``auth_failures``, ``replay_drops``,
``crc_failures``) are exposed for diagnostics only.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import stat
import struct
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from protocol_hc12 import lipo_1s_soc_percent
from sl1_keystore import Keystore, KeystoreError, derive_sl1_keys, ensure_outside_repo

SL1_VERSION = 1
SL1_HEADER_SIZE = 16
SL1_TAG_SIZE = 16
SL1_OVERHEAD = SL1_HEADER_SIZE + SL1_TAG_SIZE
SL1_MAX_PLAINTEXT = 224

OBC_ADDRESS = 10
GS_ADDRESS = 1
TELEMETRY_PORT = 10
COMMAND_PORT = 20

MSG_TELEMETRY = 1
MSG_COMMAND = 2
MSG_RESPONSE = 3

CSP_VERSION = 2
CSP_HEADER_SIZE = 6

KISS_FEND = 0xC0
KISS_FESC = 0xDB
KISS_TFEND = 0xDC
KISS_TFESC = 0xDD
KISS_TNC_DATA = 0x00

STATE_VERSION = 1


class SecureLinkError(KeystoreError):
    """Base error for SL1 protocol failures."""


class AuthenticationError(SecureLinkError):
    """AEAD tag verification failed (wrong key or tampered frame)."""


class ReplayError(SecureLinkError):
    """Replayed or out-of-order boot_id/seq rejected."""


class MalformedFrameError(SecureLinkError):
    """Invalid header, port/type binding, CRC or envelope length."""


class StateError(SecureLinkError):
    """Persistent GS state could not be loaded or saved."""


# ---------------------------------------------------------------------------
# ChaCha20-Poly1305 (RFC 8439)
# ---------------------------------------------------------------------------

_MASK32 = 0xFFFFFFFF


def _rotl32(value: int, count: int) -> int:
    return ((value << count) | (value >> (32 - count))) & _MASK32


def _chacha20_block(key: bytes, nonce: bytes, counter: int) -> bytes:
    if len(key) != 32 or len(nonce) != 12:
        raise ValueError("ChaCha20 requires 32-byte key and 12-byte nonce")
    state = [
        0x61707865,
        0x3320646E,
        0x79622D32,
        0x6B206574,
        *struct.unpack("<8I", key),
        counter & _MASK32,
        *struct.unpack("<3I", nonce),
    ]
    x = list(state)

    def qr(a: int, b: int, c: int, d: int) -> None:
        x[a] = (x[a] + x[b]) & _MASK32
        x[d] = _rotl32(x[d] ^ x[a], 16)
        x[c] = (x[c] + x[d]) & _MASK32
        x[b] = _rotl32(x[b] ^ x[c], 12)
        x[a] = (x[a] + x[b]) & _MASK32
        x[d] = _rotl32(x[d] ^ x[a], 8)
        x[c] = (x[c] + x[d]) & _MASK32
        x[b] = _rotl32(x[b] ^ x[c], 7)

    for _ in range(10):
        qr(0, 4, 8, 12)
        qr(1, 5, 9, 13)
        qr(2, 6, 10, 14)
        qr(3, 7, 11, 15)
        qr(0, 5, 10, 15)
        qr(1, 6, 11, 12)
        qr(2, 7, 8, 13)
        qr(3, 4, 9, 14)

    out = [(x[i] + state[i]) & _MASK32 for i in range(16)]
    return struct.pack("<16I", *out)


def _chacha20_xor(key: bytes, nonce: bytes, counter: int, data: bytes) -> bytes:
    out = bytearray(len(data))
    pos = 0
    while pos < len(data):
        block = _chacha20_block(key, nonce, counter)
        counter += 1
        chunk = data[pos : pos + 64]
        out[pos : pos + len(chunk)] = bytes(a ^ b for a, b in zip(chunk, block))
        pos += 64
    return bytes(out)


def _poly1305_mac(key: bytes, message: bytes) -> bytes:
    if len(key) != 32:
        raise ValueError("Poly1305 requires a 32-byte one-time key")
    r = int.from_bytes(key[:16], "little") & 0x0FFFFFFC0FFFFFFC0FFFFFFC0FFFFFFF
    s = int.from_bytes(key[16:32], "little")
    prime = (1 << 130) - 5
    acc = 0
    for offset in range(0, len(message), 16):
        chunk = message[offset : offset + 16]
        block = int.from_bytes(chunk, "little") + (1 << (8 * len(chunk)))
        acc = ((acc + block) * r) % prime
    return ((acc + s) & ((1 << 128) - 1)).to_bytes(16, "little")


def _pad16(data: bytes) -> bytes:
    rem = len(data) % 16
    return b"" if rem == 0 else b"\x00" * (16 - rem)


def chacha20_poly1305_encrypt(key: bytes, nonce: bytes, aad: bytes, plaintext: bytes) -> bytes:
    """Return ciphertext || 16-byte tag (RFC 8439)."""
    otk = _chacha20_block(key, nonce, 0)[:32]
    ciphertext = _chacha20_xor(key, nonce, 1, plaintext)
    mac_data = (
        aad
        + _pad16(aad)
        + ciphertext
        + _pad16(ciphertext)
        + struct.pack("<QQ", len(aad), len(ciphertext))
    )
    tag = _poly1305_mac(otk, mac_data)
    return ciphertext + tag


def chacha20_poly1305_decrypt(key: bytes, nonce: bytes, aad: bytes, sealed: bytes) -> bytes:
    """Verify tag and return plaintext; raise AuthenticationError on failure."""
    if len(sealed) < SL1_TAG_SIZE:
        raise AuthenticationError("ciphertext shorter than tag")
    ciphertext, tag = sealed[:-SL1_TAG_SIZE], sealed[-SL1_TAG_SIZE:]
    otk = _chacha20_block(key, nonce, 0)[:32]
    mac_data = (
        aad
        + _pad16(aad)
        + ciphertext
        + _pad16(ciphertext)
        + struct.pack("<QQ", len(aad), len(ciphertext))
    )
    expected = _poly1305_mac(otk, mac_data)
    if not hmac.compare_digest(expected, tag):
        raise AuthenticationError("AEAD tag mismatch")
    return _chacha20_xor(key, nonce, 1, ciphertext)


# ---------------------------------------------------------------------------
# CSP v2 + CRC-32C (Castagnoli, matching libcsp csp_crc32.c)
# ---------------------------------------------------------------------------


def _make_crc32c_table() -> tuple[int, ...]:
    table = []
    for i in range(256):
        crc = i
        for _ in range(8):
            crc = (crc >> 1) ^ 0x82F63B78 if (crc & 1) else crc >> 1
        table.append(crc)
    return tuple(table)


_CRC32C_TABLE = _make_crc32c_table()


def crc32c(data: bytes) -> int:
    crc = 0xFFFFFFFF
    for byte in data:
        crc = _CRC32C_TABLE[(crc ^ byte) & 0xFF] ^ (crc >> 8)
    return crc ^ 0xFFFFFFFF


@dataclass(frozen=True)
class CspPacket:
    prio: int
    src: int
    dst: int
    sport: int
    dport: int
    flags: int
    payload: bytes


def encode_csp_header(
    src: int, dst: int, sport: int, dport: int, prio: int = 0, flags: int = 0
) -> bytes:
    if not (0 <= prio <= 3 and 0 <= src <= 0x3FFF and 0 <= dst <= 0x3FFF):
        raise MalformedFrameError("CSP priority/address out of range")
    if not (0 <= sport <= 0x3F and 0 <= dport <= 0x3F and 0 <= flags <= 0x3F):
        raise MalformedFrameError("CSP port/flags out of range")
    value = (prio << 46) | (dst << 32) | (src << 18) | (dport << 12) | (sport << 6) | flags
    return value.to_bytes(CSP_HEADER_SIZE, "big")


def encode_csp_packet(
    src: int, dst: int, sport: int, dport: int, payload: bytes, prio: int = 0, flags: int = 0
) -> bytes:
    """Encode CSP v2 packet: 6-byte header + payload + CRC-32C (header+payload)."""
    header = encode_csp_header(src, dst, sport, dport, prio, flags)
    body = header + payload
    return body + struct.pack(">I", crc32c(body))


def decode_csp_packet(frame: bytes) -> CspPacket:
    """Decode a CSP v2 packet and verify CRC-32C (with or without header)."""
    if len(frame) < CSP_HEADER_SIZE + 4:
        raise MalformedFrameError("CSP packet too short")
    body, crc_bytes = frame[:-4], frame[-4:]
    stored = struct.unpack(">I", crc_bytes)[0]
    if crc32c(body) != stored and crc32c(body[CSP_HEADER_SIZE:]) != stored:
        raise MalformedFrameError("CSP CRC-32C mismatch")
    header = body[:CSP_HEADER_SIZE]
    value = int.from_bytes(header, "big")
    return CspPacket(
        prio=(value >> 46) & 0x3,
        dst=(value >> 32) & 0x3FFF,
        src=(value >> 18) & 0x3FFF,
        dport=(value >> 12) & 0x3F,
        sport=(value >> 6) & 0x3F,
        flags=value & 0x3F,
        payload=body[CSP_HEADER_SIZE:],
    )


# ---------------------------------------------------------------------------
# KISS framing
# ---------------------------------------------------------------------------


def encode_kiss_frame(csp_bytes: bytes) -> bytes:
    """Wrap CSP bytes in a KISS frame: FEND, TNC_DATA, escaped data, FEND."""
    out = bytearray([KISS_FEND, KISS_TNC_DATA])
    for byte in csp_bytes:
        if byte == KISS_FEND:
            out.extend((KISS_FESC, KISS_TFEND))
        elif byte == KISS_FESC:
            out.extend((KISS_FESC, KISS_TFESC))
        else:
            out.append(byte)
    out.append(KISS_FEND)
    return bytes(out)


class KissDecoder:
    """Streaming KISS decoder returning unescaped CSP payloads."""

    def __init__(self) -> None:
        self._in_frame = False
        self._skip_tnc = False
        self._escaped = False
        self._buf = bytearray()

    def reset(self) -> None:
        self._in_frame = False
        self._skip_tnc = False
        self._escaped = False
        self._buf.clear()

    def feed(self, data: bytes) -> list[bytes]:
        frames: list[bytes] = []
        for byte in data:
            if byte == KISS_FEND:
                if self._in_frame and len(self._buf) > 0 and not self._escaped:
                    frames.append(bytes(self._buf))
                self._in_frame = True
                self._skip_tnc = True
                self._escaped = False
                self._buf.clear()
                continue
            if not self._in_frame:
                continue
            if self._skip_tnc:
                self._skip_tnc = False
                continue
            if self._escaped:
                self._escaped = False
                if byte == KISS_TFEND:
                    self._buf.append(KISS_FEND)
                elif byte == KISS_TFESC:
                    self._buf.append(KISS_FESC)
                else:
                    self._buf.append(byte)
            elif byte == KISS_FESC:
                self._escaped = True
            else:
                self._buf.append(byte)
        return frames


# ---------------------------------------------------------------------------
# Telemetry payload decoding
# ---------------------------------------------------------------------------

_TLM_EXPECTED_SIZE = 64

# Explicit field-by-field unpack avoids format string drift with the C struct.
_TLM_STRUCT = struct.Struct(
    "<"
    "I"  # ts
    "I"  # rtc
    "B"  # mode
    "h"  # roll
    "h"  # pitch
    "h"  # yaw
    "h"  # temp *10
    "h"  # humidity *10
    "H"  # lux
    "i"  # gps_lat *1e7
    "i"  # gps_lon *1e7
    "h"  # gps_alt
    "B"  # gps_valid
    "B"  # gps_sats
    "h"  # bus_mv
    "h"  # bus_ma
    "h"  # bus_mw
    "h"  # battery_mv
    "h"  # solar_mv
    "h"  # solar_ma
    "h"  # solar_mw
    "h"  # sun_x *100
    "h"  # sun_y *100
    "h"  # mag_x *100
    "h"  # mag_y *100
    "h"  # mag_z *100
    "H"  # radiation
    "H"  # image_count
    "B"  # payload_rail_enabled
    "B"  # flags
    "B"  # crc8
)


def _crc8_maxim(data: bytes) -> int:
    crc = 0
    for byte in data:
        extract = byte
        for _ in range(8):
            total = (crc ^ extract) & 0x01
            crc >>= 1
            if total:
                crc ^= 0x8C
            extract >>= 1
    return crc


def decode_telemetry_payload(payload: bytes) -> dict[str, Any]:
    """Decode the 64-byte telemetry_packet_t plaintext into dashboard fields."""
    if len(payload) != _TLM_EXPECTED_SIZE:
        raise MalformedFrameError(f"telemetry payload must be 64 bytes, got {len(payload)}")
    if _crc8_maxim(payload[:63]) != payload[63]:
        raise MalformedFrameError("telemetry CRC-8/MAXIM mismatch")

    fields = _TLM_STRUCT.unpack(payload)
    (
        ts,
        rtc,
        mode,
        roll,
        pitch,
        yaw,
        temp,
        humidity,
        lux,
        gps_lat,
        gps_lon,
        gps_alt,
        gps_valid,
        gps_sats,
        bus_mv,
        bus_ma,
        bus_mw,
        battery_mv,
        solar_mv,
        solar_ma,
        solar_mw,
        sun_x,
        sun_y,
        mag_x,
        mag_y,
        mag_z,
        radiation,
        image_count,
        payload_rail_enabled,
        flags,
        crc,
    ) = fields
    soc = lipo_1s_soc_percent(battery_mv) if battery_mv > 0 else None
    return {
        "timestamp": ts,
        "rtc": rtc,
        "mode": mode,
        "attitude_roll": roll / 10.0,
        "attitude_pitch": pitch / 10.0,
        "attitude_yaw": yaw / 10.0,
        "temperature": temp / 10.0,
        "humidity": humidity / 10.0,
        "lux": lux,
        "gps_lat": gps_lat / 1e7,
        "gps_lon": gps_lon / 1e7,
        "gps_alt": gps_alt,
        "gps_valid": bool(gps_valid),
        "satellites": gps_sats,
        "voltage": bus_mv,
        "current": bus_ma,
        "power": bus_mw,
        "battery_mv": battery_mv,
        "vbat_voltage": round(battery_mv / 1000.0, 2) if battery_mv > 0 else None,
        "obc_battery_soc": int(round(soc)) if soc is not None else 0,
        "solar_voltage_mv": solar_mv,
        "solar_current_ma": solar_ma,
        "solar_power_mw": solar_mw,
        "sun_sensor_x": sun_x / 100.0,
        "sun_sensor_y": sun_y / 100.0,
        "mag_x": mag_x / 100.0,
        "mag_y": mag_y / 100.0,
        "mag_z": mag_z / 100.0,
        "radiation": radiation,
        "image_count": image_count,
        "payload_rail_enabled": bool(payload_rail_enabled),
        "flags": flags,
        "crc8": crc,
    }


# ---------------------------------------------------------------------------
# SL1 session
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class DecryptedMessage:
    msg_type: int
    key_id: int
    boot_id: int
    seq: int
    plaintext: bytes


class SecureLinkSession:
    """GS-side SL1 session bound to a Keystore and persistent state file."""

    def __init__(self, keystore: Keystore, state_path: str | os.PathLike[str]) -> None:
        self.keystore = keystore
        self.state_path = Path(state_path).expanduser().resolve()
        ensure_outside_repo(self.state_path)

        self._keys: dict[int, tuple[bytes, bytes]] = {}
        for key_id in keystore.key_ids:
            bundle = keystore.export_bundle(key_id)
            psk = bytes.fromhex(bundle["psk_hex"])
            self._keys[key_id] = derive_sl1_keys(psk)

        self._tx_boot_id = 0
        self._tx_seq = 0
        self._received: dict[int, tuple[int, int]] = {}
        self.auth_failures = 0
        self.replay_drops = 0
        self.crc_failures = 0
        self.other_errors = 0
        self._kiss = KissDecoder()
        self._load_or_init_state()

    # -- state -------------------------------------------------------------

    def _load_or_init_state(self) -> None:
        data: dict[str, Any] = {}
        if self.state_path.exists():
            try:
                data = json.loads(self.state_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise StateError(f"cannot read SL1 state: {exc}") from exc
            if not isinstance(data, dict) or data.get("version") != STATE_VERSION:
                raise StateError("unsupported or malformed SL1 state file")
            if data.get("sat_id") != self.keystore.sat_id:
                raise StateError("SL1 state sat_id does not match keystore")
            received_raw = data.get("received", {})
            if not isinstance(received_raw, dict):
                raise StateError("malformed SL1 received state")
            for key_str, entry in received_raw.items():
                try:
                    key_id = int(key_str)
                    last_boot = int(entry["last_boot_id"])
                    last_seq = int(entry["last_seq"])
                except (KeyError, TypeError, ValueError) as exc:
                    raise StateError("malformed SL1 replay entry") from exc
                if not (1 <= key_id <= 255 and 0 <= last_boot <= 0xFFFFFFFF and last_seq >= 0):
                    raise StateError("out-of-range SL1 replay entry")
                self._received[key_id] = (last_boot, last_seq)

        previous = int(data.get("tx_boot_id", 0))
        if not (0 <= previous <= 0xFFFFFFFF):
            raise StateError("malformed SL1 tx_boot_id")
        if previous >= 0xFFFFFFFF:
            raise StateError("SL1 tx_boot_id exhausted")
        self._tx_boot_id = previous + 1
        self._tx_seq = 0
        self._save_state()

    def _save_state(self) -> None:
        payload = {
            "version": STATE_VERSION,
            "sat_id": self.keystore.sat_id,
            "tx_boot_id": self._tx_boot_id,
            "received": {
                str(key_id): {"last_boot_id": boot_id, "last_seq": seq}
                for key_id, (boot_id, seq) in sorted(self._received.items())
            },
        }
        ensure_outside_repo(self.state_path)
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(payload, indent=2) + "\n"
        fd, tmp_name = tempfile.mkstemp(
            prefix=".sl1_state_", suffix=".tmp", dir=str(self.state_path.parent)
        )
        try:
            os.fchmod(fd, stat.S_IRUSR | stat.S_IWUSR)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(text)
            os.replace(tmp_name, self.state_path)
            os.chmod(self.state_path, stat.S_IRUSR | stat.S_IWUSR)
        except OSError as exc:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise StateError(f"cannot persist SL1 state: {exc}") from exc

    # -- helpers -----------------------------------------------------------

    @property
    def tx_boot_id(self) -> int:
        return self._tx_boot_id

    def _next_seq(self) -> int:
        if self._tx_seq >= 0xFFFFFFFFFFFFFFFF:
            raise StateError("SL1 TX sequence exhausted")
        self._tx_seq += 1
        return self._tx_seq

    @staticmethod
    def _build_envelope(
        *,
        msg_type: int,
        key_id: int,
        boot_id: int,
        seq: int,
        src: int,
        dst: int,
        sport: int,
        dport: int,
        key: bytes,
        plaintext: bytes,
    ) -> bytes:
        header = (
            struct.pack(">BBBB", SL1_VERSION, msg_type, key_id, 0)
            + struct.pack(">I", boot_id)
            + struct.pack(">Q", seq)
        )
        nonce = struct.pack(">I", boot_id) + struct.pack(">Q", seq)
        aad = header + bytes((src, dst, sport, dport))
        sealed = chacha20_poly1305_encrypt(key, nonce, aad, plaintext)
        return header + sealed

    def build_command_envelope(self, plaintext: bytes, key_id: int | None = None) -> bytes:
        """Build an SL1 uplink command envelope (type 2, GS->OBC, ports 20/20)."""
        if not (1 <= len(plaintext) <= SL1_MAX_PLAINTEXT):
            raise MalformedFrameError("command plaintext must be 1..224 bytes")
        target = self.keystore.primary_key_id if key_id is None else key_id
        if target not in self._keys:
            raise KeystoreError(f"key_id {target} not active")
        key_up = self._keys[target][0]
        seq = self._next_seq()
        return self._build_envelope(
            msg_type=MSG_COMMAND,
            key_id=target,
            boot_id=self._tx_boot_id,
            seq=seq,
            src=GS_ADDRESS,
            dst=OBC_ADDRESS,
            sport=COMMAND_PORT,
            dport=COMMAND_PORT,
            key=key_up,
            plaintext=plaintext,
        )

    def encode_command_csp(self, plaintext: bytes, key_id: int | None = None) -> bytes:
        """Return a CSP v2 packet (header+payload+CRC) carrying the SL1 command."""
        envelope = self.build_command_envelope(plaintext, key_id=key_id)
        return encode_csp_packet(GS_ADDRESS, OBC_ADDRESS, COMMAND_PORT, COMMAND_PORT, envelope)

    def encode_command_kiss(self, plaintext: bytes, key_id: int | None = None) -> bytes:
        """Return a full KISS frame ready to write to the HC-12 serial port."""
        return encode_kiss_frame(self.encode_command_csp(plaintext, key_id=key_id))

    def decode_csp_downlink(self, csp_bytes: bytes) -> DecryptedMessage:
        """Verify CSP + SL1 and persist the new downlink replay state."""
        packet = decode_csp_packet(csp_bytes)
        if packet.src != OBC_ADDRESS or packet.dst != GS_ADDRESS:
            raise MalformedFrameError("CSP source/destination is not OBC->GS")
        if packet.sport not in (TELEMETRY_PORT, COMMAND_PORT) or packet.dport != packet.sport:
            raise MalformedFrameError("unexpected CSP source/destination port pair")

        envelope = packet.payload
        if not (SL1_OVERHEAD <= len(envelope) <= SL1_MAX_PLAINTEXT + SL1_OVERHEAD):
            raise MalformedFrameError("SL1 envelope length out of range")
        version, msg_type, key_id, flags = struct.unpack(">BBBB", envelope[:4])
        if version != SL1_VERSION:
            raise MalformedFrameError("unsupported SL1 version")
        if flags != 0:
            raise MalformedFrameError("non-zero SL1 flags")
        if msg_type == MSG_TELEMETRY:
            if (packet.sport, packet.dport) != (TELEMETRY_PORT, TELEMETRY_PORT):
                raise MalformedFrameError("telemetry must use CSP ports 10/10")
        elif msg_type == MSG_RESPONSE:
            if (packet.sport, packet.dport) != (COMMAND_PORT, COMMAND_PORT):
                raise MalformedFrameError("response must use CSP ports 20/20")
        else:
            raise MalformedFrameError(f"unexpected uplink message type {msg_type}")

        if key_id not in self._keys:
            raise MalformedFrameError(f"unknown key_id {key_id}")
        boot_id = struct.unpack(">I", envelope[4:8])[0]
        seq = struct.unpack(">Q", envelope[8:16])[0]
        if boot_id == 0 or seq == 0:
            raise MalformedFrameError("boot_id/seq must be non-zero")

        key_down = self._keys[key_id][1]
        last_boot, last_seq = self._received.get(key_id, (0, 0))
        if not (boot_id > last_boot or (boot_id == last_boot and seq > last_seq)):
            raise ReplayError("replayed or out-of-order SL1 frame")

        nonce = envelope[4:16]
        aad = envelope[:16] + bytes((packet.src, packet.dst, packet.sport, packet.dport))
        plaintext = chacha20_poly1305_decrypt(key_down, nonce, aad, envelope[16:])

        self._received[key_id] = (boot_id, seq)
        try:
            self._save_state()
        except StateError:
            # Roll back in-memory state so a later accepted frame can retry.
            if key_id in self._received:
                if last_boot == 0 and last_seq == 0:
                    del self._received[key_id]
                else:
                    self._received[key_id] = (last_boot, last_seq)
            raise
        return DecryptedMessage(
            msg_type=msg_type,
            key_id=key_id,
            boot_id=boot_id,
            seq=seq,
            plaintext=plaintext,
        )

    def feed_bytes(self, data: bytes) -> list[DecryptedMessage]:
        """Feed HC-12 serial bytes; decode complete KISS/SL1 frames.

        Invalid/tampered/replayed frames are dropped and counted (never raise).
        """
        messages: list[DecryptedMessage] = []
        for frame in self._kiss.feed(data):
            try:
                messages.append(self.decode_csp_downlink(frame))
            except AuthenticationError:
                self.auth_failures += 1
            except ReplayError:
                self.replay_drops += 1
            except MalformedFrameError as exc:
                if "CRC" in str(exc):
                    self.crc_failures += 1
                else:
                    self.other_errors += 1
            except SecureLinkError:
                self.other_errors += 1
        return messages
