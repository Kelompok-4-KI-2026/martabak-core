"""
core/asymmetric_engine.py
=========================
Asymmetric cryptography engine for Martabak Core (Tugas 2: Cross-User Sharing).

Standard enforced
-----------------
* RSA-2048 minimum (supports RSA-3072 and RSA-4096 for HQ / high-trust nodes).
* PKCS#1 OAEP padding with SHA-256 (``Crypto.Cipher.PKCS1_OAEP`` + ``SHA256``).
* Raw / textbook RSA is strictly prohibited.
"""

from Crypto.Cipher import PKCS1_OAEP
from Crypto.Hash import SHA256
from Crypto.PublicKey import RSA

MIN_RSA_KEY_BITS = 2048


class AsymmetricEngine:
    """
    Handles RSA-2048/4096 keypair generation, public key validation,
    and RSA-OAEP (SHA-256) encryption/decryption for out-of-band key transfer.
    """

    @staticmethod
    def _validate_key_size(key_size: int) -> None:
        if isinstance(key_size, bool) or not isinstance(key_size, int) or key_size < MIN_RSA_KEY_BITS:
            raise ValueError(f"RSA key size must be at least {MIN_RSA_KEY_BITS} bits")

    @staticmethod
    def _import_rsa_key(key_pem: str, passphrase: str | None = None) -> RSA.RsaKey:
        if not isinstance(key_pem, str) or not key_pem.strip():
            raise ValueError("RSA PEM key must be a non-empty string")
        try:
            rsa_key = RSA.import_key(key_pem.strip(), passphrase=passphrase)
        except (ValueError, IndexError, TypeError) as exc:
            raise ValueError(f"Invalid RSA key or passphrase: {exc}") from exc

        if rsa_key.size_in_bits() < MIN_RSA_KEY_BITS:
            raise ValueError(
                f"RSA key size ({rsa_key.size_in_bits()} bits) is below minimum {MIN_RSA_KEY_BITS} bits"
            )
        return rsa_key

    @staticmethod
    def generate_keypair(key_size: int = 2048, passphrase: str | None = None) -> dict:
        """
        Generate a fresh RSA keypair (2048-bit minimum; 4096-bit supported).

        When *passphrase* is supplied, the private PEM is encrypted using PKCS#8
        (``scryptAndAES128-CBC``). Otherwise, standard unencrypted PEM is returned.
        """
        AsymmetricEngine._validate_key_size(key_size)

        rsa_key = RSA.generate(key_size)
        if passphrase is not None:
            if not isinstance(passphrase, str) or not passphrase:
                raise ValueError("Passphrase must be a non-empty string when provided")
            private_pem = rsa_key.export_key(
                format="PEM",
                passphrase=passphrase,
                pkcs=8,
                protection="scryptAndAES128-CBC",
            ).decode("utf-8")
        else:
            private_pem = rsa_key.export_key(format="PEM").decode("utf-8")

        public_pem = rsa_key.public_key().export_key(format="PEM").decode("utf-8")
        return {
            "private_key_pem": private_pem,
            "public_key_pem": public_pem,
            "key_size": key_size,
        }

    @staticmethod
    def validate_public_key(public_key_pem: str) -> bool:
        """Return ``True`` if *public_key_pem* is a valid RSA public key >= 2048 bits."""
        try:
            key = AsymmetricEngine._import_rsa_key(public_key_pem)
            return not key.has_private()
        except ValueError:
            return False

    @staticmethod
    def encrypt_with_public_key(payload_bytes: bytes, recipient_public_key_pem: str) -> bytes:
        """
        Encrypt *payload_bytes* (e.g., an ephemeral symmetric key) using the
        recipient's RSA public key with PKCS#1 OAEP (SHA-256).
        """
        if not isinstance(payload_bytes, (bytes, bytearray)):
            raise TypeError("payload_bytes must be bytes")

        recipient_key = AsymmetricEngine._import_rsa_key(recipient_public_key_pem)
        cipher_rsa = PKCS1_OAEP.new(recipient_key.public_key(), hashAlgo=SHA256)
        return cipher_rsa.encrypt(bytes(payload_bytes))

    @staticmethod
    def decrypt_with_private_key(
        encrypted_payload: bytes,
        recipient_private_key_pem: str,
        passphrase: str | None = None,
    ) -> bytes:
        """
        Decrypt *encrypted_payload* using the recipient's RSA private key
        with PKCS#1 OAEP (SHA-256).
        """
        if not isinstance(encrypted_payload, (bytes, bytearray)) or not encrypted_payload:
            raise ValueError("encrypted_payload must be non-empty bytes")

        private_key = AsymmetricEngine._import_rsa_key(
            recipient_private_key_pem, passphrase=passphrase
        )
        if not private_key.has_private():
            raise ValueError("Provided key is not an RSA private key")

        cipher_rsa = PKCS1_OAEP.new(private_key, hashAlgo=SHA256)
        return cipher_rsa.decrypt(bytes(encrypted_payload))
