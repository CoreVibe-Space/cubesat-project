"""Tests for SL1 provisioning keystore helper (S1b #94)."""

import json
import os
import stat
import sys
from pathlib import Path

import pytest

sys.path.insert(
    0,
    os.path.join(
        os.path.dirname(__file__), "..", "..", "ground-station", "hil", "cubesat-hil"
    ),
)

import sl1_keystore as ks

# Public test vector from LucasMed/cubesat-obc docs/protocol/test-vectors/secure_link_v1.json
TEST_PSK = bytes(range(32))
TEST_PSK_HEX = TEST_PSK.hex()
EXPECTED_KEY_UP = "8862076d55fcc6eaaf525e32bee48a2485ac22fcbb5ae4e600bb31fc74859aaf"
EXPECTED_KEY_DOWN = "a35e6ef59c243447d1ff2cef89723cbeb35bad2bcb6ac1dcfb4779581d087deb"
TEST_BUNDLE = {
    "sat_id": "obc-01",
    "protocol": "sl1",
    "key_id": 1,
    "psk_hex": TEST_PSK_HEX,
}


def _bundle(**overrides):
    raw = dict(TEST_BUNDLE)
    raw.update(overrides)
    return ks.normalize_bundle(raw)


class TestDerivation:
    def test_matches_shared_secure_link_vector(self):
        key_up, key_down = ks.derive_sl1_keys(TEST_PSK)
        assert key_up.hex() == EXPECTED_KEY_UP
        assert key_down.hex() == EXPECTED_KEY_DOWN

    def test_rejects_bad_psk(self):
        with pytest.raises(ks.BundleError):
            ks.derive_sl1_keys(b"short")
        with pytest.raises(ks.BundleError):
            ks.derive_sl1_keys(b"\x00" * 32)
        with pytest.raises(ks.BundleError):
            ks.derive_sl1_keys(b"\xaa" * 32)


class TestBundle:
    def test_normalize_valid(self):
        b = ks.normalize_bundle(TEST_BUNDLE)
        assert b.sat_id == "obc-01"
        assert b.key_id == 1
        assert b.psk == TEST_PSK
        assert b.key_class == "test"
        assert b.to_dict() == TEST_BUNDLE

    def test_flight_class(self):
        b = _bundle(key_id=128)
        assert b.key_class == "flight"

    @pytest.mark.parametrize(
        "overrides",
        [
            {"protocol": "plain"},
            {"key_id": 0},
            {"key_id": 256},
            {"key_id": True},
            {"sat_id": ""},
            {"sat_id": "a" * 16},
            {"sat_id": "bad\x01id"},
            {"psk_hex": "00" * 32},
            {"psk_hex": "aa" * 32},
            {"psk_hex": "zz" * 32},
            {"psk_hex": TEST_PSK_HEX[:-2]},
            {"unknown": 1},
        ],
    )
    def test_rejects_invalid_bundle(self, overrides):
        raw = dict(TEST_BUNDLE)
        raw.update(overrides)
        with pytest.raises(ks.BundleError) as exc:
            ks.normalize_bundle(raw)
        assert TEST_PSK_HEX not in str(exc.value)

    def test_missing_field_rejected(self):
        raw = dict(TEST_BUNDLE)
        del raw["key_id"]
        with pytest.raises(ks.BundleError):
            ks.normalize_bundle(raw)

    def test_load_and_export(self, tmp_path):
        bundle_path = tmp_path / "bundle.json"
        bundle_path.write_text(json.dumps(TEST_BUNDLE))
        bundle = ks.load_bundle(bundle_path)
        store = ks.Keystore.from_bundle(bundle)
        assert store.export_bundle() == TEST_BUNDLE
        assert store.derive_keys()[0].hex() == EXPECTED_KEY_UP


class TestKeystore:
    def test_save_load_roundtrip_outside_repo(self, tmp_path):
        store = ks.Keystore.from_bundle(_bundle())
        path = tmp_path / "secure" / "sl1_keystore.json"
        store.save(path)
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        loaded = ks.Keystore.load(path)
        assert loaded.to_dict() == store.to_dict()
        assert loaded.derive_keys()[1].hex() == EXPECTED_KEY_DOWN

    def test_refuses_path_inside_git_repo(self):
        repo_root = Path(__file__).resolve().parents[2]
        assert (repo_root / ".git").exists()
        store = ks.Keystore.from_bundle(_bundle())
        with pytest.raises(ks.KeystoreError):
            store.save(repo_root / "should_not_exist.json")
        assert not (repo_root / "should_not_exist.json").exists()
        with pytest.raises(ks.KeystoreError):
            ks.Keystore.load(repo_root / "README.md")

    def test_rotation_import_primary_remove(self, tmp_path):
        old = _bundle(key_id=1)
        new = _bundle(key_id=2, psk_hex=bytes(range(32, 64)).hex())
        store = ks.Keystore.from_bundle(old)

        store.import_bundle(new, make_primary=True)
        assert store.key_ids == [1, 2]
        assert store.primary_key_id == 2
        assert store.export_bundle()["key_id"] == 2
        assert store.export_bundle(1)["key_id"] == 1
        assert store.derive_keys(1)[0].hex() == EXPECTED_KEY_UP

        # Rotation window is full at 2 keys.
        third = _bundle(key_id=3, psk_hex=bytes(range(64, 96)).hex())
        with pytest.raises(ks.KeystoreError):
            store.import_bundle(third)

        # Cannot remove primary or last key.
        with pytest.raises(ks.KeystoreError):
            store.remove_key(2)
        store.remove_key(1)
        assert store.key_ids == [2]
        with pytest.raises(ks.KeystoreError):
            store.remove_key(2)

        # Keeps working after persistence.
        path = tmp_path / "ks.json"
        store.save(path)
        assert ks.Keystore.load(path).to_dict() == store.to_dict()

    def test_import_rejects_duplicate_wrong_sat_or_protocol(self):
        store = ks.Keystore.from_bundle(_bundle(key_id=1))
        with pytest.raises(ks.KeystoreError):
            store.import_bundle(_bundle(key_id=1))
        with pytest.raises(ks.KeystoreError):
            store.import_bundle(_bundle(key_id=2, sat_id="obc-02"))
        assert store.key_ids == [1]

    def test_set_primary(self):
        store = ks.Keystore.from_bundle(_bundle(key_id=1))
        store.import_bundle(_bundle(key_id=2, psk_hex=bytes(range(32, 64)).hex()))
        store.set_primary(2)
        assert store.primary_key_id == 2
        with pytest.raises(ks.KeystoreError):
            store.set_primary(9)

    @pytest.mark.parametrize(
        "mutate",
        [
            lambda d: d.update(version=2),
            lambda d: d.update(extra=1),
            lambda d: d.update(primary_key_id=9),
            lambda d: d.update(keys=[]),
            lambda d: d.update(
                keys=[
                    {"key_id": 1, "psk_hex": TEST_PSK_HEX},
                    {"key_id": 1, "psk_hex": TEST_PSK_HEX},
                ]
            ),
            lambda d: d.update(
                keys=[
                    {"key_id": 1, "psk_hex": TEST_PSK_HEX},
                    {"key_id": 2, "psk_hex": TEST_PSK_HEX},
                    {"key_id": 3, "psk_hex": TEST_PSK_HEX},
                ]
            ),
            lambda d: d["keys"][0].update(extra=1),
            lambda d: d["keys"][0].update(psk_hex="00" * 32),
        ],
    )
    def test_from_dict_rejects_invalid(self, mutate):
        raw = ks.Keystore.from_bundle(_bundle()).to_dict()
        mutate(raw)
        with pytest.raises(ks.KeystoreError) as exc:
            ks.Keystore.from_dict(raw)
        assert TEST_PSK_HEX not in str(exc.value)

    def test_load_bad_files(self, tmp_path):
        bad_json = tmp_path / "bad.json"
        bad_json.write_text("{not json")
        with pytest.raises(ks.KeystoreError):
            ks.Keystore.load(bad_json)
        with pytest.raises(ks.KeystoreError):
            ks.Keystore.load(tmp_path / "missing.json")
