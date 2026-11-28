"""
core/share_crypto.py
====================
Hybrid encryption packaging for Martabak Core cross-user data sharing.

Workflow
--------
1. Re-encrypt the decrypted vault asset with a fresh ephemeral symmetric key
   via :class:`core.cipher_engine.MartabakCipherEngine` (never reusing the
   owner's master vault key).
2. Wrap the ephemeral symmetric key with the recipient's RSA public key via
   :class:`core.asymmetric_engine.AsymmetricEngine` (RSA-OAEP + SHA-256).
3. Serialize metadata and wrapped key into an armored out-of-band string
   prefixed with ``MARTABAK-SHARE-`` safe for WhatsApp / Email transmission.
4. Provide unwrap and full decryption helpers with SHA-256 integrity verification.
"""

import base64
import binascii
import hashlib
import hmac
import json
import re

from core.asymmetric_engine import AsymmetricEngine
from core.cipher_engine import MartabakCipherEngine

_B64URL_RE = re.compile(r"^[A-Za-z0-9\-_=]+$")


class ShareCryptoManager:
    """
    Generates dedicated ephemeral symmetric share keys, re-encrypts assets,
    and constructs/unwraps armored out-of-band cipher packages.
    """

    ARMOR_PREFIX = "MARTABAK-SHARE-"
    PACKAGE_VERSION = 1

    @staticmethod
    def create_share_package(
        original_file_bytes: bytes,
        cipher_type: str,
        recipient_public_key_pem: str,
        file_id: int,
        share_request_id: int,
    ) -> dict:
        """
        Re-encrypt *original_file_bytes* with a fresh ephemeral symmetric key,
        wrap that key with *recipient_public_key_pem* (RSA-OAEP SHA-256), and
        format an armored out-of-band string for WhatsApp / Email dispatch.
        """
        if not isinstance(original_file_bytes, (bytes, bytearray)):
            raise TypeError("original_file_bytes must be bytes")

        raw_bytes = bytes(original_file_bytes)
        shared_cipher_result = MartabakCipherEngine.encrypt_data(raw_bytes, cipher_type)
        symmetric_share_key = shared_cipher_result["key"]
        iv = shared_cipher_result.get("iv")
        normalized_cipher = shared_cipher_result["cipher_type"]

        encrypted_symmetric_key = AsymmetricEngine.encrypt_with_public_key(
            symmetric_share_key,
            recipient_public_key_pem,
        )

        plaintext_sha256 = hashlib.sha256(raw_bytes).hexdigest()
        iv_hex = iv.hex() if iv else None

        oob_payload = {
            "v": ShareCryptoManager.PACKAGE_VERSION,
            "fid": file_id,
            "srid": share_request_id,
            "c": normalized_cipher,
            "iv": iv_hex,
            "ek": base64.b64encode(encrypted_symmetric_key).decode("ascii"),
            "h": plaintext_sha256,
        }
        oob_json_bytes = json.dumps(oob_payload, separators=(",", ":")).encode("utf-8")
        armored_text = (
            ShareCryptoManager.ARMOR_PREFIX
            + base64.urlsafe_b64encode(oob_json_bytes).decode("ascii")
        )

        return {
            "reencrypted_ciphertext": shared_cipher_result["ciphertext"],
            "raw_symmetric_key": symmetric_share_key,
            "encrypted_symmetric_key": encrypted_symmetric_key,
            "armored_oob_package": armored_text,
            "iv_hex": iv_hex,
            "cipher_type": normalized_cipher,
            "plaintext_sha256": plaintext_sha256,
        }

    @staticmethod
    def unpack_and_decrypt_key(
        armored_text: str,
        recipient_private_key_pem: str,
        passphrase: str | None = None,
    ) -> dict:
        """
        Parse an out-of-band ``MARTABAK-SHARE-`` package and unwrap the
        ephemeral symmetric key using the recipient's RSA private key.
        """
        if not isinstance(armored_text, str):
            raise ValueError("Invalid Martabak Core share package format")

        cleaned = armored_text.strip()
        if not cleaned.startswith(ShareCryptoManager.ARMOR_PREFIX):
            raise ValueError("Invalid Martabak Core share package format")

        encoded_part = "".join(cleaned[len(ShareCryptoManager.ARMOR_PREFIX):].split())
        if not encoded_part or not _B64URL_RE.fullmatch(encoded_part):
            raise ValueError("Corrupted share package encoding")

        padded = encoded_part + "=" * (-len(encoded_part) % 4)
        try:
            oob_json_bytes = base64.urlsafe_b64decode(padded.encode("ascii"))
            payload = json.loads(oob_json_bytes.decode("utf-8"))
        except (binascii.Error, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"Corrupted share package payload: {exc}") from exc

        if not isinstance(payload, dict):
            raise ValueError("Corrupted share package structure")
        if payload.get("v") != ShareCryptoManager.PACKAGE_VERSION:
            raise ValueError(f"Unsupported share package version: {payload.get('v')!r}")

        required_fields = {"fid", "srid", "c", "ek"}
        missing = required_fields - set(payload.keys())
        if missing:
            raise ValueError(f"Share package missing required fields: {sorted(missing)}")

        try:
            encrypted_symmetric_key = base64.b64decode(payload["ek"], validate=True)
        except (binascii.Error, TypeError) as exc:
            raise ValueError(f"Corrupted encrypted symmetric key: {exc}") from exc

        iv_raw = payload.get("iv")
        try:
            iv = bytes.fromhex(iv_raw) if iv_raw else None
        except (ValueError, TypeError) as exc:
            raise ValueError(f"Corrupted share package IV: {exc}") from exc

        decrypted_symmetric_key = AsymmetricEngine.decrypt_with_private_key(
            encrypted_symmetric_key,
            recipient_private_key_pem,
            passphrase=passphrase,
        )

        return {
            "file_id": payload["fid"],
            "share_request_id": payload["srid"],
            "cipher_type": payload["c"],
            "iv": iv,
            "symmetric_key": decrypted_symmetric_key,
            "plaintext_sha256": payload.get("h"),
        }

    @staticmethod
    def decrypt_shared_payload(
        reencrypted_ciphertext: bytes,
        armored_text: str,
        recipient_private_key_pem: str,
        passphrase: str | None = None,
    ) -> dict:
        """
        Unwrap an armored out-of-band package, decrypt *reencrypted_ciphertext*,
        and verify the SHA-256 checksum when embedded in the package.
        """
        if not isinstance(reencrypted_ciphertext, (bytes, bytearray)):
            raise TypeError("reencrypted_ciphertext must be bytes")

        unwrapped = ShareCryptoManager.unpack_and_decrypt_key(
            armored_text,
            recipient_private_key_pem,
            passphrase=passphrase,
        )
        plaintext = MartabakCipherEngine.decrypt_data(
            ciphertext=bytes(reencrypted_ciphertext),
            key=unwrapped["symmetric_key"],
            cipher_type=unwrapped["cipher_type"],
            iv=unwrapped["iv"],
        )

        actual_sha256 = hashlib.sha256(plaintext).hexdigest()
        expected_sha256 = unwrapped.get("plaintext_sha256")
        if expected_sha256 is not None and not hmac.compare_digest(actual_sha256, expected_sha256):
            raise ValueError(
                "Decrypted payload SHA-256 checksum mismatch (corrupted or tampered ciphertext)"
            )

        return {
            "plaintext": plaintext,
            "sha256": actual_sha256,
            "file_id": unwrapped["file_id"],
            "share_request_id": unwrapped["share_request_id"],
            "cipher_type": unwrapped["cipher_type"],
        }
