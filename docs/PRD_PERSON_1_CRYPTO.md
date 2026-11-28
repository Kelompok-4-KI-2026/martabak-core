# 📄 PRD 1: Cryptography & Security Core (Person 1)

* **Target Teammate:** Person 1 (Security & Crypto Specialist)
* **Branch to Create:** `feature/crypto-engine`
* **File to Create:** `core/cipher_engine.py` and `core/key_manager.py`

---

### **1. Objective**

Implement the cryptographic engine for **Martabak Core** using Python (`pycryptodome`). This module must securely encrypt and decrypt four required data types (personal data, identity document scans, office documents, and videos) using **AES, DES, and RC4**.

### **2. Strict Technical Constraints (Assignment Rules)**

* **No ECB Mode:** Electronic Codebook (ECB) mode is strictly prohibited. You **must** use secure block cipher modes of operation such as **CBC** (Cipher Block Chaining) or **CTR** with proper IV/Nonce management.


* **Data Integrity:** Decryption must return the file **100% intact** (exact binary match with the original uploaded file, with zero corruption).


* **Cipher Support:** Must explicitly support and implement all three requested ciphers:


1. **AES** (e.g., AES-256 in CBC mode with PKCS7 padding)
2. **DES** (e.g., DES in CBC mode with proper key/IV handling)
3. **RC4** (Stream cipher implementation)



---

### **3. Implementation Blueprint (`core/cipher_engine.py`)**

Give this code structure to Person 1 (or let their AI assistant implement it based on these exact specifications):

```python
from Crypto.Cipher import AES, DES, ARC4
from Crypto.Util.Padding import pad, unpad
import os

class MartabakCipherEngine:
    """
    Core encryption and decryption engine supporting AES, DES, and RC4.
    Strictly enforces non-ECB block cipher modes (CBC).
    """
    
    @staticmethod
    def encrypt_data(file_bytes: bytes, cipher_type: str) -> dict:
        """
        Encrypts raw file bytes using the specified cipher.
        Returns ciphertext bytes along with necessary IV/Nonce metadata.
        """
        cipher_type = cipher_type.upper()
        
        if cipher_type == "AES":
            key = os.urandom(32) # 256-bit key
            cipher = AES.new(key, AES.MODE_CBC)
            ciphertext = cipher.encrypt(pad(file_bytes, AES.block_size))
            return {
                "ciphertext": ciphertext,
                "key": key,
                "iv": cipher.iv,
                "mode": "CBC"
            }
            
        elif cipher_type == "DES":
            key = os.urandom(8) # 64-bit key for DES
            cipher = DES.new(key, DES.MODE_CBC)
            ciphertext = cipher.encrypt(pad(file_bytes, DES.block_size))
            return {
                "ciphertext": ciphertext,
                "key": key,
                "iv": cipher.iv,
                "mode": "CBC"
            }
            
        elif cipher_type == "RC4":
            key = os.urandom(16) # RC4 key stream
            cipher = ARC4.new(key)
            ciphertext = cipher.encrypt(file_bytes)
            return {
                "ciphertext": ciphertext,
                "key": key,
                "iv": None, # RC4 doesn't use IV
                "mode": "STREAM"
            }
        else:
            raise ValueError(f"Unsupported cipher type: {cipher_type}")

    @staticmethod
    def decrypt_data(ciphertext: bytes, key: bytes, cipher_type: str, iv: bytes = None) -> bytes:
        """
        Decrypts ciphertext back to original raw bytes ensuring 100% integrity.
        """
        cipher_type = cipher_type.upper()
        
        if cipher_type == "AES":
            cipher = AES.new(key, AES.MODE_CBC, iv=iv)
            return unpad(cipher.decrypt(ciphertext), AES.block_size)
            
        elif cipher_type == "DES":
            cipher = DES.new(key, DES.MODE_CBC, iv=iv)
            return unpad(cipher.decrypt(ciphertext), DES.block_size)
            
        elif cipher_type == "RC4":
            cipher = ARC4.new(key)
            return cipher.decrypt(ciphertext)
        else:
            raise ValueError(f"Unsupported cipher type: {cipher_type}")

```

---

### **4. Acceptance Criteria (Definition of Done)**

* [ ] Code runs without throwing padding or key-size errors.
* [ ] Successfully encrypts and decrypts a test file (e.g., a PDF or image) using AES, DES, and RC4 with identical output checksums.
* [ ] Atomic git commits made during development (e.g., *"feat: implement AES-CBC encryption"*, *"feat: add RC4 stream handling"*).

---

## 🚀 TUGAS 2: SECURE CROSS-USER DATA SHARING EXTENSION

* **Target Teammate:** Person 1 (Security & Cryptography Specialist)
* **Branch to Create:** `feature/crypto-asymmetric-sharing`
* **Files to Update/Create:** `core/asymmetric_engine.py`, `core/share_crypto.py`, `core/key_manager.py`

### **1. Tugas 2 Context & Objective**

In Tugas 2, **Martabak Core** introduces peer-to-peer and HQ-to-branch secure data sharing. Central HQ and franchise outlets must be able to share sensitive culinary recipes, kitchen masterclass SOP videos, and partner KTP/identity scans with other specific users upon request.

The core cryptographic requirements for Person 1:
1. When a share request is approved, generate a **fresh, dedicated symmetric key** specifically for that data share grant.
2. Protect this symmetric key during external transmission by encrypting it using **asymmetric cryptography** (requester's RSA public key).
3. The encrypted key package will be sent **out-of-band (e.g., WhatsApp, Email)** to the requester.
4. Provide cryptographic unwrap and decryption routines for the requester using their private key.
5. Ensure secure storage of all symmetric share keys and asymmetric credentials in `core/key_manager.py`.

### **2. Strict Technical Constraints (Tugas 2 Rules)**

* **Asymmetric Standard:** Implement **RSA** (minimum 2048-bit, support 4096-bit for HQ) with **PKCS#1 OAEP** (Optimal Asymmetric Encryption Padding) and **SHA-256** hash digest (`Crypto.Cipher.PKCS1_OAEP`, `Crypto.PublicKey.RSA`).
* **Strict Prohibition - No Textbook / Raw RSA:** Raw RSA ($c = m^e \pmod n$) without OAEP padding is strictly forbidden due to malleability, deterministic ciphertext leakages, and Coppersmith lattice attack vulnerabilities.
* **Ephemeral Symmetric Share Keys:** Generate an independent, cryptographically secure 256-bit symmetric key (`os.urandom(32)`) for each approved share. Never directly transmit the owner's master vault storage key.
* **Armored Out-of-Band Package:** Serialize the encrypted symmetric key, IV, cipher mode, and file metadata into an armored, URL-safe Base64 string prefixed with `MARTABAK-SHARE-` for error-free copying over WhatsApp and Email.

### **3. Implementation Blueprint**

#### **Step A: Asymmetric Cryptography Engine (`core/asymmetric_engine.py`)**

```python
import os
from Crypto.PublicKey import RSA
from Crypto.Cipher import PKCS1_OAEP
from Crypto.Hash import SHA256

class AsymmetricEngine:
    """
    Handles RSA-2048/4096 keypair generation, public key distribution,
    and RSA-OAEP asymmetric encryption/decryption for secure out-of-band key transfer.
    """

    @staticmethod
    def generate_keypair(key_size: int = 2048) -> dict:
        """
        Generates a fresh RSA keypair.
        Returns PEM-encoded private and public keys.
        """
        if key_size < 2048:
            raise ValueError("RSA key size must be at least 2048 bits")
        
        rsa_key = RSA.generate(key_size)
        private_pem = rsa_key.export_key(format="PEM").decode("utf-8")
        public_pem = rsa_key.publickey().export_key(format="PEM").decode("utf-8")
        
        return {
            "private_key_pem": private_pem,
            "public_key_pem": public_pem,
            "key_size": key_size
        }

    @staticmethod
    def encrypt_with_public_key(payload_bytes: bytes, recipient_public_key_pem: str) -> bytes:
        """
        Encrypts a payload (symmetric share key) using recipient's RSA public key with OAEP padding.
        """
        recipient_key = RSA.import_key(recipient_public_key_pem)
        cipher_rsa = PKCS1_OAEP.new(recipient_key, hashAlgo=SHA256)
        encrypted_payload = cipher_rsa.encrypt(payload_bytes)
        return encrypted_payload

    @staticmethod
    def decrypt_with_private_key(encrypted_payload: bytes, recipient_private_key_pem: str) -> bytes:
        """
        Decrypts payload using recipient's RSA private key.
        """
        private_key = RSA.import_key(recipient_private_key_pem)
        cipher_rsa = PKCS1_OAEP.new(private_key, hashAlgo=SHA256)
        decrypted_payload = cipher_rsa.decrypt(encrypted_payload)
        return decrypted_payload
```

#### **Step B: Share Key Packaging & Re-encryption (`core/share_crypto.py`)**

```python
import os
import json
import base64
from core.asymmetric_engine import AsymmetricEngine
from core.cipher_engine import MartabakCipherEngine

class ShareCryptoManager:
    """
    Generates dedicated symmetric share keys, re-encrypts vault assets,
    and constructs armored out-of-band cipher packages for WhatsApp/Email transmission.
    """

    @staticmethod
    def create_share_package(
        original_file_bytes: bytes,
        cipher_type: str,
        recipient_public_key_pem: str,
        file_id: int,
        share_request_id: int
    ) -> dict:
        """
        1. Encrypts the asset under a fresh dedicated symmetric share key.
        2. Wraps the symmetric key with recipient's RSA public key (RSA-OAEP).
        3. Formats an armored out-of-band string for external transmission.
        """
        # Encrypt with dedicated fresh symmetric key
        shared_cipher_result = MartabakCipherEngine.encrypt_data(original_file_bytes, cipher_type)
        symmetric_share_key = shared_cipher_result["key"]
        iv = shared_cipher_result.get("iv")

        # Asymmetrically encrypt the symmetric share key
        encrypted_symmetric_key = AsymmetricEngine.encrypt_with_public_key(
            symmetric_share_key,
            recipient_public_key_pem
        )

        # Build armored payload for WhatsApp/Email transmission
        oob_payload = {
            "v": 1,
            "fid": file_id,
            "srid": share_request_id,
            "c": cipher_type.upper(),
            "iv": iv.hex() if iv else None,
            "ek": base64.b64encode(encrypted_symmetric_key).decode("ascii")
        }
        oob_json_bytes = json.dumps(oob_payload).encode("utf-8")
        armored_text = "MARTABAK-SHARE-" + base64.urlsafe_b64encode(oob_json_bytes).decode("ascii")

        return {
            "reencrypted_ciphertext": shared_cipher_result["ciphertext"],
            "raw_symmetric_key": symmetric_share_key,
            "encrypted_symmetric_key": encrypted_symmetric_key,
            "armored_oob_package": armored_text,
            "iv_hex": iv.hex() if iv else None,
            "cipher_type": cipher_type.upper()
        }

    @staticmethod
    def unpack_and_decrypt_key(armored_text: str, recipient_private_key_pem: str) -> dict:
        """
        Unpacks out-of-band package from WhatsApp/Email and decrypts the symmetric share key.
        """
        if not armored_text.startswith("MARTABAK-SHARE-"):
            raise ValueError("Invalid Martabak Core share package format")
        
        encoded_part = armored_text.replace("MARTABAK-SHARE-", "").strip()
        oob_json_bytes = base64.urlsafe_b64decode(encoded_part.encode("ascii"))
        payload = json.loads(oob_json_bytes.decode("utf-8"))

        encrypted_symmetric_key = base64.b64decode(payload["ek"])
        decrypted_symmetric_key = AsymmetricEngine.decrypt_with_private_key(
            encrypted_symmetric_key,
            recipient_private_key_pem
        )

        return {
            "file_id": payload["fid"],
            "share_request_id": payload["srid"],
            "cipher_type": payload["c"],
            "iv": bytes.fromhex(payload["iv"]) if payload.get("iv") else None,
            "symmetric_key": decrypted_symmetric_key
        }
```

### **4. Tugas 2 Acceptance Criteria (Person 1)**

* [ ] RSA-2048 & RSA-4096 keypair generation implemented cleanly using `pycryptodome`.
* [ ] Symmetric share key is encrypted using RSA-OAEP with SHA-256 (strictly non-ECB, no raw RSA).
* [ ] Out-of-band payload is safely armored in Base64 and unwrap routine successfully recovers symmetric key with exact byte match.
* [ ] Re-encrypted file decrypts 100% intact with identical SHA-256 checksum to the original file.
* [ ] Unit test in `tests/test_sharing_crypto.py` covering keygen, public key encryption, private key decryption, and corrupted ciphertext handling.
