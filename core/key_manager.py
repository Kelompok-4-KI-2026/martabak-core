"""
core/key_manager.py
===================
Secure key persistence layer for Martabak Core.

Design
------
* Vault symmetric keys are stored as separate binary objects:
  ``<identifier>.key``.
* Ephemeral share symmetric keys (Tugas 2) are isolated as:
  ``share_<share_id>.key``.
* Asymmetric RSA credentials (Tugas 2) are stored as:
  ``rsa_<user_identifier>.priv.pem`` (0o600) and
  ``rsa_<user_identifier>.pub.pem``.
* Key material never enters the database — the database stores only identifiers
  and metadata pointers.
* Two backends:
    - Explicit ``keys_dir`` -> local folder (tests / dev). Permissions for
      symmetric keys and private RSA keys are locked to **0o600**.
    - No ``keys_dir`` + Supabase Storage configured -> the ``keys`` bucket.
      This is the production path (Vercel, read-only filesystem).
"""

import os
import stat
from pathlib import Path

_STORAGE_IMPORT_ERROR: Exception | None = None
try:
    from core.storage_client import BUCKET_KEYS, get_storage
except Exception as exc:  # pragma: no cover - allows offline unit tests with explicit keys_dir
    BUCKET_KEYS = "keys"
    get_storage = None  # type: ignore[assignment]
    _STORAGE_IMPORT_ERROR = exc

# Default storage directory (relative to the project root).
# Used only for the local backend; pass a custom `keys_dir` to override.
_DEFAULT_KEYS_DIR = Path(__file__).resolve().parent.parent / "keys"


class KeyManager:
    """
    Utility class for persisting and retrieving vault keys, ephemeral share keys,
    and RSA asymmetric credentials.
    """

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _use_storage(keys_dir: Path | None) -> bool:
        """True when this call should go through the remote storage backend."""
        if keys_dir is not None:
            return False
        if get_storage is None:
            raise RuntimeError(
                "Storage backend unavailable without explicit keys_dir."
            ) from _STORAGE_IMPORT_ERROR
        return get_storage().is_remote

    @staticmethod
    def _resolve_dir(keys_dir: Path | None) -> Path:
        """Return the keys directory, creating it (mode 0o700) if needed."""
        directory = Path(keys_dir) if keys_dir else _DEFAULT_KEYS_DIR
        directory.mkdir(parents=True, exist_ok=True)
        os.chmod(directory, stat.S_IRWXU)
        return directory

    @staticmethod
    def _validate_identifier(identifier: str | int, allow_int: bool = False) -> str:
        """Validate identifier to prevent empty names or path-traversal attacks."""
        if allow_int and isinstance(identifier, int) and not isinstance(identifier, bool):
            identifier_str = str(identifier)
        elif isinstance(identifier, str):
            identifier_str = identifier
        else:
            raise ValueError(f"Invalid key identifier: {identifier!r}.")

        if (
            not identifier_str
            or identifier_str in {".", ".."}
            or "/" in identifier_str
            or "\\" in identifier_str
            or "\x00" in identifier_str
            or identifier_str != Path(identifier_str).name
        ):
            raise ValueError(
                f"Invalid key identifier: '{identifier}'. "
                "Must be a plain filename with no path separators."
            )
        return identifier_str

    @staticmethod
    def _object_path(object_name: str, directory: Path) -> Path:
        return directory / Path(object_name).name

    @staticmethod
    def _save_object(
        object_name: str,
        data: bytes,
        keys_dir: Path | None = None,
        restrict_owner_only: bool = True,
    ) -> Path:
        if KeyManager._use_storage(keys_dir):
            stored_name = get_storage().upload(BUCKET_KEYS, object_name, data)
            return Path(stored_name)

        directory = KeyManager._resolve_dir(keys_dir)
        path = KeyManager._object_path(object_name, directory)
        path.write_bytes(data)
        mode = (
            stat.S_IRUSR | stat.S_IWUSR
            if restrict_owner_only
            else stat.S_IRUSR | stat.S_IWUSR | stat.S_IRGRP | stat.S_IROTH
        )
        os.chmod(path, mode)
        return path

    @staticmethod
    def _load_object(object_name: str, identifier: str, keys_dir: Path | None = None) -> bytes:
        if KeyManager._use_storage(keys_dir):
            return get_storage().download(BUCKET_KEYS, object_name)

        directory = KeyManager._resolve_dir(keys_dir)
        path = KeyManager._object_path(object_name, directory)
        if not path.exists():
            raise FileNotFoundError(
                f"No key found for identifier '{identifier}' in {directory}."
            )
        return path.read_bytes()

    @staticmethod
    def _delete_object(object_name: str, identifier: str, keys_dir: Path | None = None) -> None:
        if KeyManager._use_storage(keys_dir):
            if not get_storage().exists(BUCKET_KEYS, object_name):
                raise FileNotFoundError(
                    f"Cannot delete: no key found for identifier '{identifier}'."
                )
            get_storage().delete(BUCKET_KEYS, object_name)
            return

        directory = KeyManager._resolve_dir(keys_dir)
        path = KeyManager._object_path(object_name, directory)
        if not path.exists():
            raise FileNotFoundError(
                f"Cannot delete: no key found for identifier '{identifier}'."
            )
        path.unlink()

    @staticmethod
    def _object_exists(object_name: str, keys_dir: Path | None = None) -> bool:
        if KeyManager._use_storage(keys_dir):
            return get_storage().exists(BUCKET_KEYS, object_name)

        directory = KeyManager._resolve_dir(keys_dir)
        return KeyManager._object_path(object_name, directory).exists()

    # ------------------------------------------------------------------
    # Public API — Vault Master Symmetric Keys
    # ------------------------------------------------------------------

    @staticmethod
    def save_key(
        key: bytes,
        identifier: str,
        keys_dir: Path | None = None,
    ) -> Path:
        """Persist *key* bytes under ``<identifier>.key`` (0o600 locally)."""
        safe_id = KeyManager._validate_identifier(identifier)
        return KeyManager._save_object(f"{safe_id}.key", key, keys_dir=keys_dir)

    @staticmethod
    def load_key(
        identifier: str,
        keys_dir: Path | None = None,
    ) -> bytes:
        """Retrieve the key bytes for *identifier*."""
        safe_id = KeyManager._validate_identifier(identifier)
        return KeyManager._load_object(f"{safe_id}.key", safe_id, keys_dir=keys_dir)

    @staticmethod
    def delete_key(
        identifier: str,
        keys_dir: Path | None = None,
    ) -> None:
        """Permanently remove the key file for *identifier*."""
        safe_id = KeyManager._validate_identifier(identifier)
        KeyManager._delete_object(f"{safe_id}.key", safe_id, keys_dir=keys_dir)

    @staticmethod
    def key_exists(
        identifier: str,
        keys_dir: Path | None = None,
    ) -> bool:
        """Return ``True`` if a key file exists for *identifier*."""
        safe_id = KeyManager._validate_identifier(identifier)
        return KeyManager._object_exists(f"{safe_id}.key", keys_dir=keys_dir)

    # ------------------------------------------------------------------
    # Public API — Ephemeral Share Symmetric Keys (Tugas 2)
    # ------------------------------------------------------------------

    @staticmethod
    def save_share_key(
        key: bytes,
        share_id: str | int,
        keys_dir: Path | None = None,
    ) -> Path:
        """Persist an ephemeral symmetric share key under ``share_<share_id>.key``."""
        if not isinstance(key, (bytes, bytearray)) or not key:
            raise ValueError("Share key must be non-empty bytes")
        safe_id = KeyManager._validate_identifier(share_id, allow_int=True)
        return KeyManager._save_object(
            f"share_{safe_id}.key", bytes(key), keys_dir=keys_dir
        )

    @staticmethod
    def load_share_key(
        share_id: str | int,
        keys_dir: Path | None = None,
    ) -> bytes:
        """Retrieve the ephemeral symmetric share key for *share_id*."""
        safe_id = KeyManager._validate_identifier(share_id, allow_int=True)
        return KeyManager._load_object(
            f"share_{safe_id}.key", f"share_{safe_id}", keys_dir=keys_dir
        )

    @staticmethod
    def delete_share_key(
        share_id: str | int,
        keys_dir: Path | None = None,
    ) -> None:
        """Revoke and delete the stored ephemeral share key for *share_id*."""
        safe_id = KeyManager._validate_identifier(share_id, allow_int=True)
        KeyManager._delete_object(
            f"share_{safe_id}.key", f"share_{safe_id}", keys_dir=keys_dir
        )

    @staticmethod
    def share_key_exists(
        share_id: str | int,
        keys_dir: Path | None = None,
    ) -> bool:
        """Return ``True`` if a share key exists for *share_id*."""
        safe_id = KeyManager._validate_identifier(share_id, allow_int=True)
        return KeyManager._object_exists(f"share_{safe_id}.key", keys_dir=keys_dir)

    # ------------------------------------------------------------------
    # Public API — Asymmetric RSA Credentials (Tugas 2)
    # ------------------------------------------------------------------

    @staticmethod
    def save_rsa_keypair(
        user_identifier: str | int,
        private_key_pem: str,
        public_key_pem: str,
        keys_dir: Path | None = None,
    ) -> dict[str, Path]:
        """
        Persist a user's RSA PEM keypair under ``rsa_<user_identifier>.priv.pem``
        (0o600 locally) and ``rsa_<user_identifier>.pub.pem``.
        """
        if not isinstance(private_key_pem, str) or not private_key_pem.strip():
            raise ValueError("private_key_pem must be a non-empty string")
        if not isinstance(public_key_pem, str) or not public_key_pem.strip():
            raise ValueError("public_key_pem must be a non-empty string")

        safe_id = KeyManager._validate_identifier(user_identifier, allow_int=True)
        priv_path = KeyManager._save_object(
            f"rsa_{safe_id}.priv.pem",
            private_key_pem.encode("utf-8"),
            keys_dir=keys_dir,
            restrict_owner_only=True,
        )
        pub_path = KeyManager._save_object(
            f"rsa_{safe_id}.pub.pem",
            public_key_pem.encode("utf-8"),
            keys_dir=keys_dir,
            restrict_owner_only=False,
        )
        return {
            "private_key_path": priv_path,
            "public_key_path": pub_path,
        }

    @staticmethod
    def load_rsa_private_key(
        user_identifier: str | int,
        keys_dir: Path | None = None,
    ) -> str:
        """Retrieve a user's RSA private key PEM."""
        safe_id = KeyManager._validate_identifier(user_identifier, allow_int=True)
        return KeyManager._load_object(
            f"rsa_{safe_id}.priv.pem", f"rsa_{safe_id}.priv", keys_dir=keys_dir
        ).decode("utf-8")

    @staticmethod
    def load_rsa_public_key(
        user_identifier: str | int,
        keys_dir: Path | None = None,
    ) -> str:
        """Retrieve a user's RSA public key PEM."""
        safe_id = KeyManager._validate_identifier(user_identifier, allow_int=True)
        return KeyManager._load_object(
            f"rsa_{safe_id}.pub.pem", f"rsa_{safe_id}.pub", keys_dir=keys_dir
        ).decode("utf-8")

    @staticmethod
    def delete_rsa_keypair(
        user_identifier: str | int,
        keys_dir: Path | None = None,
    ) -> None:
        """Delete both RSA private and public PEM files for *user_identifier*."""
        safe_id = KeyManager._validate_identifier(user_identifier, allow_int=True)
        KeyManager._delete_object(
            f"rsa_{safe_id}.priv.pem", f"rsa_{safe_id}.priv", keys_dir=keys_dir
        )
        if KeyManager._object_exists(f"rsa_{safe_id}.pub.pem", keys_dir=keys_dir):
            KeyManager._delete_object(
                f"rsa_{safe_id}.pub.pem", f"rsa_{safe_id}.pub", keys_dir=keys_dir
            )

    @staticmethod
    def rsa_keypair_exists(
        user_identifier: str | int,
        keys_dir: Path | None = None,
    ) -> bool:
        """Return ``True`` if both RSA private and public keys exist for *user_identifier*."""
        safe_id = KeyManager._validate_identifier(user_identifier, allow_int=True)
        return KeyManager._object_exists(
            f"rsa_{safe_id}.priv.pem", keys_dir=keys_dir
        ) and KeyManager._object_exists(f"rsa_{safe_id}.pub.pem", keys_dir=keys_dir)
