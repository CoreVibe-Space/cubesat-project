"""SL1 provisioning bundle and local keystore helper (Security MVP v1 — S1b #94).

Implements the ground-station side of the shared provisioning format defined
in LucasMed/cubesat-obc `docs/security/PROVISIONING_V1.md` and
`docs/protocol/SECURE_LINK_V1.md`:

- Validate provisioning bundles (``sat_id``, ``protocol == "sl1"``, ``key_id``
  1..255, 32-byte non-degenerate PSK hex).
- Derive the SL1 directional keys with HKDF-SHA-256 (cross-checked against the
  shared Secure Link v1 test vectors).
- Import/export bundles to a local keystore JSON file stored OUTSIDE any git
  work tree (mode 0600), supporting up to two active ``key_id`` values for
  rotation and an explicit primary key for transmission.

Key material is never printed; keep keystore and bundle files private.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SL1_PROTOCOL = "sl1"
SL1_RECORD_VERSION = 1
PSK_SIZE = 32
MAX_ACTIVE_KEYS = 2
KEY_ID_MIN = 1
KEY_ID_MAX = 255
TEST_KEY_ID_MAX = 127
SAT_ID_MAX = 15

SL1_HKDF_SALT = b"cubesat-secure-link-v1"
SL1_INFO_UPLINK = b"secure-link-v1/uplink"
SL1_INFO_DOWNLINK = b"secure-link-v1/downlink"

_BUNDLE_FIELDS = {"sat_id", "protocol", "key_id", "psk_hex", "notes"}
_KEYSTORE_FIELDS = {"version", "sat_id", "protocol", "primary_key_id", "keys"}
_KEY_ENTRY_FIELDS = {"key_id", "psk_hex"}


class KeystoreError(ValueError):
    """Invalid bundle, keystore, or storage location."""


class BundleError(KeystoreError):
    """Invalid provisioning bundle."""


def _check_sat_id(sat_id: Any) -> str:
    if not isinstance(sat_id, str) or not (1 <= len(sat_id) <= SAT_ID_MAX):
        raise BundleError("sat_id must be a string of 1..15 characters")
    if any(not (0x20 <= ord(ch) <= 0x7E) for ch in sat_id):
        raise BundleError("sat_id must contain printable ASCII only")
    return sat_id


def _check_key_id(key_id: Any) -> int:
    if isinstance(key_id, bool) or not isinstance(key_id, int) or not (
        KEY_ID_MIN <= key_id <= KEY_ID_MAX
    ):
        raise BundleError("key_id must be an integer in 1..255")
    return key_id


def _check_psk_hex(psk_hex: Any) -> bytes:
    if not isinstance(psk_hex, str) or len(psk_hex) != PSK_SIZE * 2:
        raise BundleError("psk_hex must be 64 hex characters (32 bytes)")
    try:
        psk = bytes.fromhex(psk_hex)
    except ValueError as exc:
        raise BundleError("psk_hex is not valid hexadecimal") from exc
    if len(psk) != PSK_SIZE:
        raise BundleError("psk_hex must decode to 32 bytes")
    if len(set(psk)) == 1:
        raise BundleError("psk is degenerate (all bytes equal)")
    return psk


def key_class(key_id: int) -> str:
    """Return 'test' for key ids 1..127 and 'flight' for 128..255."""
    return "test" if key_id <= TEST_KEY_ID_MAX else "flight"


@dataclass(frozen=True)
class Bundle:
    """Validated provisioning bundle."""

    sat_id: str
    key_id: int
    psk: bytes
    protocol: str = SL1_PROTOCOL
    notes: str = ""

    @property
    def psk_hex(self) -> str:
        return self.psk.hex()

    @property
    def key_class(self) -> str:
        return key_class(self.key_id)

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "sat_id": self.sat_id,
            "protocol": self.protocol,
            "key_id": self.key_id,
            "psk_hex": self.psk_hex,
        }
        if self.notes:
            out["notes"] = self.notes
        return out


def normalize_bundle(raw: dict[str, Any]) -> Bundle:
    """Validate a raw bundle dict and return a Bundle."""
    if not isinstance(raw, dict):
        raise BundleError("bundle must be a JSON object")
    unknown = set(raw) - _BUNDLE_FIELDS
    if unknown:
        raise BundleError(f"unknown bundle field(s): {', '.join(sorted(unknown))}")
    for field in ("sat_id", "protocol", "key_id", "psk_hex"):
        if field not in raw:
            raise BundleError(f"missing bundle field: {field}")
    if raw["protocol"] != SL1_PROTOCOL:
        raise BundleError("protocol must be 'sl1'")
    notes = raw.get("notes", "")
    if not isinstance(notes, str):
        raise BundleError("notes must be a string")
    return Bundle(
        sat_id=_check_sat_id(raw["sat_id"]),
        key_id=_check_key_id(raw["key_id"]),
        psk=_check_psk_hex(raw["psk_hex"]),
        protocol=SL1_PROTOCOL,
        notes=notes,
    )


def load_bundle(path: str | os.PathLike[str]) -> Bundle:
    """Load and validate a bundle JSON file."""
    try:
        with open(path, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
    except (OSError, json.JSONDecodeError) as exc:
        raise BundleError(f"cannot read bundle {path}: {exc}") from exc
    return normalize_bundle(raw)


def hkdf_sha256(ikm: bytes, salt: bytes, info: bytes, length: int = 32) -> bytes:
    """RFC 5869 HKDF with HMAC-SHA-256 (stdlib only)."""
    if length <= 0 or length > 255 * hashlib.sha256().digest_size:
        raise ValueError("invalid HKDF output length")
    prk = hmac.new(salt, ikm, hashlib.sha256).digest()
    okm = b""
    block = b""
    counter = 1
    while len(okm) < length:
        block = hmac.new(prk, block + info + bytes([counter]), hashlib.sha256).digest()
        okm += block
        counter += 1
    return okm[:length]


def derive_sl1_keys(psk: bytes) -> tuple[bytes, bytes]:
    """Derive (key_up, key_down) exactly as SECURE_LINK_V1.md §2.1."""
    if not isinstance(psk, (bytes, bytearray)) or len(psk) != PSK_SIZE:
        raise BundleError("PSK must be 32 bytes")
    psk = bytes(psk)
    if len(set(psk)) == 1:
        raise BundleError("psk is degenerate (all bytes equal)")
    key_up = hkdf_sha256(psk, SL1_HKDF_SALT, SL1_INFO_UPLINK, PSK_SIZE)
    key_down = hkdf_sha256(psk, SL1_HKDF_SALT, SL1_INFO_DOWNLINK, PSK_SIZE)
    return key_up, key_down


def _ensure_outside_repo(path: Path) -> None:
    """Refuse to store key material inside any git work tree."""
    resolved = path.expanduser().resolve()
    for parent in [resolved, *resolved.parents]:
        if (parent / ".git").exists():
            raise KeystoreError(
                f"keystore path must be outside a git repository: {resolved}"
            )


@dataclass(frozen=True)
class KeyEntry:
    key_id: int
    psk: bytes

    @property
    def psk_hex(self) -> str:
        return self.psk.hex()

    def to_dict(self) -> dict[str, Any]:
        return {"key_id": self.key_id, "psk_hex": self.psk_hex}


class Keystore:
    """Local ground-station SL1 keystore supporting up to 2 active keys."""

    def __init__(
        self,
        sat_id: str,
        keys: list[KeyEntry],
        primary_key_id: int,
        protocol: str = SL1_PROTOCOL,
        version: int = SL1_RECORD_VERSION,
    ) -> None:
        self._validate(
            sat_id=sat_id,
            protocol=protocol,
            version=version,
            keys=keys,
            primary_key_id=primary_key_id,
        )
        self.sat_id = sat_id
        self.protocol = protocol
        self.version = version
        self._keys = list(keys)
        self._primary_key_id = primary_key_id

    @staticmethod
    def _validate(
        *,
        sat_id: str,
        protocol: str,
        version: int,
        keys: list[KeyEntry],
        primary_key_id: int,
    ) -> None:
        _check_sat_id(sat_id)
        if protocol != SL1_PROTOCOL:
            raise KeystoreError("protocol must be 'sl1'")
        if version != SL1_RECORD_VERSION:
            raise KeystoreError(f"unsupported keystore version {version}")
        if not (1 <= len(keys) <= MAX_ACTIVE_KEYS):
            raise KeystoreError("keystore must contain 1 or 2 active keys")
        seen: set[int] = set()
        for entry in keys:
            if not isinstance(entry, KeyEntry):
                raise KeystoreError("invalid key entry")
            _check_key_id(entry.key_id)
            if not isinstance(entry.psk, (bytes, bytearray)) or len(entry.psk) != PSK_SIZE:
                raise KeystoreError("PSK must be 32 bytes")
            if len(set(entry.psk)) == 1:
                raise KeystoreError("psk is degenerate (all bytes equal)")
            if entry.key_id in seen:
                raise KeystoreError("duplicate key_id in keystore")
            seen.add(entry.key_id)
        if primary_key_id not in seen:
            raise KeystoreError("primary_key_id must reference an active key")

    @classmethod
    def from_bundle(cls, bundle: Bundle) -> Keystore:
        entry = KeyEntry(key_id=bundle.key_id, psk=bundle.psk)
        return cls(
            sat_id=bundle.sat_id,
            keys=[entry],
            primary_key_id=bundle.key_id,
            protocol=bundle.protocol,
        )

    @property
    def key_ids(self) -> list[int]:
        return [entry.key_id for entry in self._keys]

    @property
    def primary_key_id(self) -> int:
        return self._primary_key_id

    def export_bundle(self, key_id: int | None = None) -> dict[str, Any]:
        """Return a bundle dict for the primary (or specified) key."""
        target = self._primary_key_id if key_id is None else key_id
        entry = self._find(target)
        return Bundle(
            sat_id=self.sat_id,
            key_id=entry.key_id,
            psk=entry.psk,
            protocol=self.protocol,
        ).to_dict()

    def import_bundle(self, bundle: Bundle, *, make_primary: bool = False) -> None:
        """Add a validated bundle during provisioning/rotation."""
        if bundle.sat_id != self.sat_id:
            raise KeystoreError("bundle sat_id does not match keystore")
        if bundle.protocol != self.protocol:
            raise KeystoreError("bundle protocol does not match keystore")
        if bundle.key_id in self.key_ids:
            raise KeystoreError("key_id already present in keystore")
        if len(self._keys) >= MAX_ACTIVE_KEYS:
            raise KeystoreError(
                "keystore already has the maximum of 2 active keys; remove the retired key first"
            )
        self._keys.append(KeyEntry(key_id=bundle.key_id, psk=bundle.psk))
        if make_primary:
            self._primary_key_id = bundle.key_id

    def remove_key(self, key_id: int) -> None:
        """Retire a secondary key (cannot remove the primary or the last key)."""
        entry = self._find(key_id)
        if len(self._keys) == 1:
            raise KeystoreError("cannot remove the last active key")
        if entry.key_id == self._primary_key_id:
            raise KeystoreError("cannot remove the primary key; set another key primary first")
        self._keys = [k for k in self._keys if k.key_id != key_id]

    def set_primary(self, key_id: int) -> None:
        """Select an active key as the primary transmit key."""
        self._find(key_id)
        self._primary_key_id = key_id

    def derive_keys(self, key_id: int | None = None) -> tuple[bytes, bytes]:
        """Derive (key_up, key_down) for the primary or specified key."""
        target = self._primary_key_id if key_id is None else key_id
        entry = self._find(target)
        return derive_sl1_keys(entry.psk)

    def _find(self, key_id: int) -> KeyEntry:
        for entry in self._keys:
            if entry.key_id == key_id:
                return entry
        raise KeystoreError(f"key_id {key_id} not present in keystore")

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "sat_id": self.sat_id,
            "protocol": self.protocol,
            "primary_key_id": self._primary_key_id,
            "keys": [entry.to_dict() for entry in self._keys],
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> Keystore:
        if not isinstance(raw, dict):
            raise KeystoreError("keystore must be a JSON object")
        unknown = set(raw) - _KEYSTORE_FIELDS
        if unknown:
            raise KeystoreError(f"unknown keystore field(s): {', '.join(sorted(unknown))}")
        for field in ("version", "sat_id", "protocol", "primary_key_id", "keys"):
            if field not in raw:
                raise KeystoreError(f"missing keystore field: {field}")
        if not isinstance(raw["keys"], list):
            raise KeystoreError("keystore keys must be a list")
        entries: list[KeyEntry] = []
        for item in raw["keys"]:
            if not isinstance(item, dict):
                raise KeystoreError("keystore key entry must be an object")
            extra = set(item) - _KEY_ENTRY_FIELDS
            if extra:
                raise KeystoreError(
                    f"unknown keystore key field(s): {', '.join(sorted(extra))}"
                )
            if "key_id" not in item or "psk_hex" not in item:
                raise KeystoreError("keystore key entry requires key_id and psk_hex")
            entries.append(
                KeyEntry(
                    key_id=_check_key_id(item["key_id"]),
                    psk=_check_psk_hex(item["psk_hex"]),
                )
            )
        return cls(
            sat_id=raw["sat_id"],
            keys=entries,
            primary_key_id=raw["primary_key_id"],
            protocol=raw["protocol"],
            version=raw["version"],
        )

    @classmethod
    def load(cls, path: str | os.PathLike[str]) -> Keystore:
        """Load a keystore JSON file from outside any git repository."""
        resolved = Path(path).expanduser().resolve()
        _ensure_outside_repo(resolved)
        try:
            with open(resolved, "r", encoding="utf-8") as fh:
                raw = json.load(fh)
        except (OSError, json.JSONDecodeError) as exc:
            raise KeystoreError(f"cannot read keystore {resolved}: {exc}") from exc
        return cls.from_dict(raw)

    def save(self, path: str | os.PathLike[str]) -> None:
        """Atomically write the keystore JSON with mode 0600 outside git."""
        resolved = Path(path).expanduser().resolve()
        _ensure_outside_repo(resolved)
        resolved.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(self.to_dict(), indent=2) + "\n"
        fd, tmp_name = tempfile.mkstemp(
            prefix=".sl1_keystore_", suffix=".tmp", dir=str(resolved.parent)
        )
        try:
            os.fchmod(fd, stat.S_IRUSR | stat.S_IWUSR)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(payload)
            os.replace(tmp_name, resolved)
            os.chmod(resolved, stat.S_IRUSR | stat.S_IWUSR)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
