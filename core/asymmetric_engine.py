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

    # PEM headers that indicate the private key payload is encrypted and
    # therefore *requires* a non-empty passphrase to deserialise.
    _ENCRYPTED_PEM_HEADERS = (
        "-----BEGIN ENCRYPTED PRIVATE KEY-----",   # PKCS#8 AES/scrypt/3DES wrapped
        "-----BEGIN ENCRYPTED RSA PRIVATE KEY-----",  # rare OpenSSL variant
    )

    @staticmethod
    def _import_rsa_key(key_pem: str, passphrase: str | None = None) -> RSA.RsaKey:
        """Import an RSA key from PEM, transparently handling all common formats:

        * ``-----BEGIN RSA PRIVATE KEY-----``        PKCS#1 (plain or legacy DEK-encrypted)
        * ``-----BEGIN PRIVATE KEY-----``             PKCS#8 unencrypted
        * ``-----BEGIN ENCRYPTED PRIVATE KEY-----``  PKCS#8 encrypted (AES-256/scrypt/3DES)
        * ``-----BEGIN PUBLIC KEY-----``              SubjectPublicKeyInfo
        * ``-----BEGIN RSA PUBLIC KEY-----``          PKCS#1 public key

        When the PEM header signals an encrypted payload and no passphrase is
        supplied the caller receives an actionable error instead of the opaque
        ``RSA key format is not supported`` that pycryptodome raises internally.
        """
        if not isinstance(key_pem, str) or not key_pem.strip():
            raise ValueError("RSA PEM key must be a non-empty string")

        pem_stripped = key_pem.strip()

        # Detect encrypted containers before attempting import so we can raise
        # a user-friendly error immediately when no passphrase was provided.
        is_encrypted_pem = any(
            pem_stripped.startswith(hdr)
            for hdr in AsymmetricEngine._ENCRYPTED_PEM_HEADERS
        )
        # Legacy PKCS#1 encrypted keys carry a Proc-Type header inside the PEM
        # block rather than a different outer marker.
        if not is_encrypted_pem and "Proc-Type: 4,ENCRYPTED" in pem_stripped:
            is_encrypted_pem = True

        if is_encrypted_pem and not passphrase:
            raise ValueError(
                "This private key is passphrase-protected (PKCS#8 / PKCS#1 encrypted). "
                "Please provide the passphrase used when the key was generated."
            )

        # Pycryptodome's import_key accepts passphrase as str or bytes.
        # Normalise to bytes so behaviour is consistent across versions.
        passphrase_bytes: bytes | None = None
        if passphrase:
            passphrase_bytes = (
                passphrase if isinstance(passphrase, bytes)
                else passphrase.encode("utf-8")
            )

        try:
            rsa_key = RSA.import_key(pem_stripped, passphrase=passphrase_bytes)
        except (ValueError, IndexError, TypeError) as exc:
            # Re-raise with a message that is useful to end-users and log pipelines.
            msg = str(exc)
            if "RSA key format is not supported" in msg or "not supported" in msg.lower():
                if is_encrypted_pem:
                    raise ValueError(
                        "Incorrect passphrase for this encrypted private key."
                    ) from exc
                raise ValueError(
                    "RSA key format is not supported. "
                    "Accepted formats: PKCS#1 (BEGIN RSA PRIVATE KEY), "
                    "PKCS#8 plain (BEGIN PRIVATE KEY), "
                    "PKCS#8 encrypted (BEGIN ENCRYPTED PRIVATE KEY)."
                ) from exc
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
