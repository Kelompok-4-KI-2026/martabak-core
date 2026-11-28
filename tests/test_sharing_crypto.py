"""
tests/test_sharing_crypto.py
============================
Unit tests for Tugas 2 cross-user asymmetric sharing cryptography:
- AsymmetricEngine (RSA-2048 & RSA-4096, PKCS#1 OAEP + SHA-256)
- ShareCryptoManager (ephemeral symmetric share key, armored OOB package,
  re-encryption & SHA-256 integrity verification)
- KeyManager extensions (ephemeral share keys & RSA keypair persistence)
"""

import hashlib
import os

import pytest
from Crypto.PublicKey import RSA

from core.asymmetric_engine import AsymmetricEngine
from core.cipher_engine import MartabakCipherEngine
from core.key_manager import KeyManager
from core.share_crypto import ShareCryptoManager


@pytest.fixture(scope="module")
def recipient_keypair_2048():
    return AsymmetricEngine.generate_keypair(key_size=2048)


@pytest.fixture(scope="module")
def other_keypair_2048():
    return AsymmetricEngine.generate_keypair(key_size=2048)


@pytest.fixture(scope="module")
def hq_keypair_4096():
    return AsymmetricEngine.generate_keypair(key_size=4096)


# ---------------------------------------------------------------------------
# AsymmetricEngine tests
# ---------------------------------------------------------------------------

class TestAsymmetricEngine:
    def test_generate_rsa_2048_and_4096(self, recipient_keypair_2048, hq_keypair_4096):
        assert recipient_keypair_2048["key_size"] == 2048
        assert "BEGIN RSA PRIVATE KEY" in recipient_keypair_2048["private_key_pem"]
        assert "BEGIN PUBLIC KEY" in recipient_keypair_2048["public_key_pem"]
        assert RSA.import_key(recipient_keypair_2048["public_key_pem"]).size_in_bits() == 2048

        assert hq_keypair_4096["key_size"] == 4096
        assert RSA.import_key(hq_keypair_4096["public_key_pem"]).size_in_bits() == 4096
        assert AsymmetricEngine.validate_public_key(hq_keypair_4096["public_key_pem"]) is True
        assert AsymmetricEngine.validate_public_key(hq_keypair_4096["private_key_pem"]) is False

    @pytest.mark.parametrize("bad_size", [512, 1024, 2047, 0, -2048, True])
    def test_rejects_weak_or_invalid_key_size(self, bad_size):
        with pytest.raises(ValueError):
            AsymmetricEngine.generate_keypair(key_size=bad_size)

    def test_rejects_weak_imported_rsa_key(self):
        weak_key = RSA.generate(1024)
        weak_pub = weak_key.public_key().export_key(format="PEM").decode("utf-8")
        weak_priv = weak_key.export_key(format="PEM").decode("utf-8")

        assert AsymmetricEngine.validate_public_key(weak_pub) is False
        with pytest.raises(ValueError, match="below minimum 2048 bits"):
            AsymmetricEngine.encrypt_with_public_key(b"0" * 32, weak_pub)
        with pytest.raises(ValueError, match="below minimum 2048 bits"):
            AsymmetricEngine.decrypt_with_private_key(b"0" * 128, weak_priv)

    def test_oaep_encrypt_decrypt_roundtrip_and_non_determinism(self, recipient_keypair_2048):
        sym_key = os.urandom(32)
        c1 = AsymmetricEngine.encrypt_with_public_key(
            sym_key, recipient_keypair_2048["public_key_pem"]
        )
        c2 = AsymmetricEngine.encrypt_with_public_key(
            sym_key, recipient_keypair_2048["public_key_pem"]
        )

        # OAEP uses random padding: identical inputs produce distinct ciphertexts
        assert c1 != c2
        assert len(c1) == 256  # 2048 bits / 8

        recovered = AsymmetricEngine.decrypt_with_private_key(
            c1, recipient_keypair_2048["private_key_pem"]
        )
        assert recovered == sym_key

    def test_passphrase_protected_private_key_roundtrip(self):
        passphrase = "outlet-bintaro-strong-passphrase"
        kp = AsymmetricEngine.generate_keypair(key_size=2048, passphrase=passphrase)
        assert "ENCRYPTED PRIVATE KEY" in kp["private_key_pem"]

        secret_key = os.urandom(32)
        wrapped = AsymmetricEngine.encrypt_with_public_key(secret_key, kp["public_key_pem"])

        assert (
            AsymmetricEngine.decrypt_with_private_key(
                wrapped, kp["private_key_pem"], passphrase=passphrase
            )
            == secret_key
        )
        with pytest.raises(ValueError):
            AsymmetricEngine.decrypt_with_private_key(
                wrapped, kp["private_key_pem"], passphrase="wrong-passphrase"
            )

    def test_pkcs8_encrypted_key_requires_passphrase(self):
        """PKCS#8 encrypted key without passphrase gives actionable error."""
        kp = AsymmetricEngine.generate_keypair(key_size=2048, passphrase="secret")
        assert "-----BEGIN ENCRYPTED PRIVATE KEY-----" in kp["private_key_pem"]

        # Encrypt something with the public key so we have valid ciphertext
        sym_key = os.urandom(32)
        encrypted = AsymmetricEngine.encrypt_with_public_key(sym_key, kp["public_key_pem"])

        # No passphrase → must raise with "passphrase-protected" in the message
        with pytest.raises(ValueError, match="passphrase-protected"):
            AsymmetricEngine.decrypt_with_private_key(encrypted, kp["private_key_pem"], passphrase=None)

    def test_pkcs8_encrypted_key_wrong_passphrase_gives_clear_error(self):
        """Wrong passphrase for PKCS#8 encrypted key gives 'Incorrect passphrase' error."""
        kp = AsymmetricEngine.generate_keypair(key_size=2048, passphrase="correct_pass")
        sym_key = os.urandom(32)
        encrypted = AsymmetricEngine.encrypt_with_public_key(sym_key, kp["public_key_pem"])

        with pytest.raises(ValueError, match="Incorrect passphrase"):
            AsymmetricEngine.decrypt_with_private_key(
                encrypted, kp["private_key_pem"], passphrase="wrong_pass"
            )

    def test_pkcs8_encrypted_key_roundtrip_with_correct_passphrase(self):
        """Full encrypt/decrypt roundtrip works with PKCS#8 encrypted key + correct passphrase."""
        kp = AsymmetricEngine.generate_keypair(key_size=2048, passphrase="my_secure_pass")
        payload = os.urandom(32)

        encrypted = AsymmetricEngine.encrypt_with_public_key(payload, kp["public_key_pem"])
        decrypted = AsymmetricEngine.decrypt_with_private_key(
            encrypted, kp["private_key_pem"], passphrase="my_secure_pass"
        )
        assert decrypted == payload

    def test_full_share_flow_with_pkcs8_passphrase_protected_recipient_key(self):
        """End-to-end share package roundtrip using PKCS#8 encrypted recipient key."""
        recipient_kp = AsymmetricEngine.generate_keypair(key_size=2048, passphrase="vault_pass")
        file_bytes = b"secret recipe data for kemang branch"

        pkg = ShareCryptoManager.create_share_package(
            original_file_bytes=file_bytes,
            cipher_type="AES",
            recipient_public_key_pem=recipient_kp["public_key_pem"],
            file_id=99,
            share_request_id=42,
        )

        # Decrypt with correct passphrase — must succeed
        result = ShareCryptoManager.decrypt_shared_payload(
            reencrypted_ciphertext=pkg["reencrypted_ciphertext"],
            armored_text=pkg["armored_oob_package"],
            recipient_private_key_pem=recipient_kp["private_key_pem"],
            passphrase="vault_pass",
        )
        assert result["plaintext"] == file_bytes

        # Decrypt with no passphrase — must fail with actionable error
        with pytest.raises(ValueError, match="passphrase-protected"):
            ShareCryptoManager.decrypt_shared_payload(
                reencrypted_ciphertext=pkg["reencrypted_ciphertext"],
                armored_text=pkg["armored_oob_package"],
                recipient_private_key_pem=recipient_kp["private_key_pem"],
                passphrase=None,
            )

    def test_corrupted_ciphertext_and_wrong_key_rejected(
        self, recipient_keypair_2048, other_keypair_2048
    ):
        sym_key = os.urandom(32)
        encrypted = AsymmetricEngine.encrypt_with_public_key(
            sym_key, recipient_keypair_2048["public_key_pem"]
        )

        # Wrong private key
        with pytest.raises(ValueError):
            AsymmetricEngine.decrypt_with_private_key(
                encrypted, other_keypair_2048["private_key_pem"]
            )

        # Corrupted ciphertext byte
        tampered = bytearray(encrypted)
        tampered[len(tampered) // 2] ^= 0xFF
        with pytest.raises(ValueError):
            AsymmetricEngine.decrypt_with_private_key(
                bytes(tampered), recipient_keypair_2048["private_key_pem"]
            )

        # Passing public key to decrypt must fail
        with pytest.raises(ValueError, match="not an RSA private key"):
            AsymmetricEngine.decrypt_with_private_key(
                encrypted, recipient_keypair_2048["public_key_pem"]
            )


# ---------------------------------------------------------------------------
# ShareCryptoManager tests
# ---------------------------------------------------------------------------

class TestShareCryptoManager:
    @pytest.mark.parametrize("cipher_type", ["AES", "DES", "RC4"])
    def test_create_unwrap_and_decrypt_sha256_integrity(
        self, cipher_type, recipient_keypair_2048
    ):
        original_payload = (
            b"RESEP RAHASIA MARTABAK MANIS HQ 2026 - "
            + bytes(range(256)) * 16
        )
        expected_sha256 = hashlib.sha256(original_payload).hexdigest()

        # Simulate owner's master vault encryption separately to ensure fresh ephemeral share key
        owner_vault = MartabakCipherEngine.encrypt_data(original_payload, cipher_type)

        package = ShareCryptoManager.create_share_package(
            original_file_bytes=original_payload,
            cipher_type=cipher_type,
            recipient_public_key_pem=recipient_keypair_2048["public_key_pem"],
            file_id=42,
            share_request_id=108,
        )

        assert package["armored_oob_package"].startswith("MARTABAK-SHARE-")
        assert package["cipher_type"] == cipher_type
        assert package["plaintext_sha256"] == expected_sha256
        assert package["raw_symmetric_key"] != owner_vault["key"]
        assert package["reencrypted_ciphertext"] != original_payload

        if cipher_type == "AES":
            assert len(package["raw_symmetric_key"]) == 32

        unwrapped = ShareCryptoManager.unpack_and_decrypt_key(
            package["armored_oob_package"],
            recipient_keypair_2048["private_key_pem"],
        )
        assert unwrapped["file_id"] == 42
        assert unwrapped["share_request_id"] == 108
        assert unwrapped["cipher_type"] == cipher_type
        assert unwrapped["symmetric_key"] == package["raw_symmetric_key"]

        # Full decryption with SHA-256 verification
        result = ShareCryptoManager.decrypt_shared_payload(
            package["reencrypted_ciphertext"],
            package["armored_oob_package"],
            recipient_keypair_2048["private_key_pem"],
        )
        assert result["plaintext"] == original_payload
        assert result["sha256"] == expected_sha256

    def test_armored_token_survives_messaging_whitespace(self, recipient_keypair_2048):
        payload = b"KTP Scan Outlet Bintaro - PDF Binary Stub"
        package = ShareCryptoManager.create_share_package(
            original_file_bytes=payload,
            cipher_type="AES",
            recipient_public_key_pem=recipient_keypair_2048["public_key_pem"],
            file_id=7,
            share_request_id=9,
        )

        token = package["armored_oob_package"]
        # Simulate line wrapping / spaces added by WhatsApp or Email forward
        wrapped_token = f"  {token[:80]}\n{token[80:160]}  \r\n{token[160:]}  "

        decrypted = ShareCryptoManager.decrypt_shared_payload(
            package["reencrypted_ciphertext"],
            wrapped_token,
            recipient_keypair_2048["private_key_pem"],
        )
        assert decrypted["plaintext"] == payload

    @pytest.mark.parametrize("cipher_type", ["AES", "DES", "RC4"])
    def test_corrupted_reencrypted_ciphertext_rejected(
        self, cipher_type, recipient_keypair_2048
    ):
        payload = b"SOP Dapur Rahasia Outlet 01" * 10
        package = ShareCryptoManager.create_share_package(
            original_file_bytes=payload,
            cipher_type=cipher_type,
            recipient_public_key_pem=recipient_keypair_2048["public_key_pem"],
            file_id=3,
            share_request_id=11,
        )

        # Flip the last byte so CBC padding or RC4 stream + SHA-256 rejects it
        corrupted_ct = bytearray(package["reencrypted_ciphertext"])
        corrupted_ct[-1] ^= 0x01

        with pytest.raises(ValueError):
            ShareCryptoManager.decrypt_shared_payload(
                bytes(corrupted_ct),
                package["armored_oob_package"],
                recipient_keypair_2048["private_key_pem"],
            )

    @pytest.mark.parametrize(
        "bad_token",
        [
            "",
            "WRONG-PREFIX-abc",
            "MARTABAK-SHARE-",
            "MARTABAK-SHARE-not_valid_json_base64!!!",
            "MARTABAK-SHARE-e30=",  # '{}' missing version/fields
        ],
    )
    def test_malformed_armored_package_rejected(self, bad_token, recipient_keypair_2048):
        with pytest.raises(ValueError):
            ShareCryptoManager.unpack_and_decrypt_key(
                bad_token, recipient_keypair_2048["private_key_pem"]
            )

    def test_wrong_recipient_cannot_unwrap_package(
        self, recipient_keypair_2048, other_keypair_2048
    ):
        package = ShareCryptoManager.create_share_package(
            original_file_bytes=b"Confidential franchise ledger",
            cipher_type="AES",
            recipient_public_key_pem=recipient_keypair_2048["public_key_pem"],
            file_id=10,
            share_request_id=20,
        )
        with pytest.raises(ValueError):
            ShareCryptoManager.unpack_and_decrypt_key(
                package["armored_oob_package"],
                other_keypair_2048["private_key_pem"],
            )


# ---------------------------------------------------------------------------
# KeyManager Tugas 2 tests
# ---------------------------------------------------------------------------

class TestKeyManagerSharing:
    def test_share_symmetric_key_roundtrip(self, tmp_path):
        keys_dir = tmp_path / "keys"
        share_key = os.urandom(32)

        assert KeyManager.share_key_exists(99, keys_dir=keys_dir) is False
        KeyManager.save_share_key(share_key, 99, keys_dir=keys_dir)
        assert KeyManager.share_key_exists(99, keys_dir=keys_dir) is True
        assert KeyManager.load_share_key(99, keys_dir=keys_dir) == share_key

        KeyManager.delete_share_key(99, keys_dir=keys_dir)
        assert KeyManager.share_key_exists(99, keys_dir=keys_dir) is False
        with pytest.raises(FileNotFoundError):
            KeyManager.load_share_key(99, keys_dir=keys_dir)

    def test_rsa_keypair_storage_roundtrip(self, tmp_path, recipient_keypair_2048):
        keys_dir = tmp_path / "keys"
        user_id = "outlet_tebet_01"

        assert KeyManager.rsa_keypair_exists(user_id, keys_dir=keys_dir) is False
        KeyManager.save_rsa_keypair(
            user_id,
            recipient_keypair_2048["private_key_pem"],
            recipient_keypair_2048["public_key_pem"],
            keys_dir=keys_dir,
        )
        assert KeyManager.rsa_keypair_exists(user_id, keys_dir=keys_dir) is True
        assert (
            KeyManager.load_rsa_private_key(user_id, keys_dir=keys_dir)
            == recipient_keypair_2048["private_key_pem"]
        )
        assert (
            KeyManager.load_rsa_public_key(user_id, keys_dir=keys_dir)
            == recipient_keypair_2048["public_key_pem"]
        )

        KeyManager.delete_rsa_keypair(user_id, keys_dir=keys_dir)
        assert KeyManager.rsa_keypair_exists(user_id, keys_dir=keys_dir) is False

    def test_share_and_rsa_path_traversal_rejected(self, tmp_path):
        keys_dir = tmp_path / "keys"
        with pytest.raises(ValueError):
            KeyManager.save_share_key(b"secret", "../escape", keys_dir=keys_dir)
        with pytest.raises(ValueError):
            KeyManager.save_rsa_keypair(
                "subdir\\user", "priv", "pub", keys_dir=keys_dir
            )
