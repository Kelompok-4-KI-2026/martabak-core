# 📄 PRD 2: Backend & Database (Person 2)

* **Target Teammate:** Person 2 (Backend & Database Developer)
* **Branch to Create:** `feature/backend-api`
* **Files to Manage:** `database.py`, `models/`, `routers/auth_router.py`, `routers/vault_router.py`, `main.py`

---

### **1. Objective**

Build the FastAPI application server, database models using SQLAlchemy with PostgreSQL, and endpoints handling user authentication, metadata tracking, and secure multipart file uploads/downloads for **Martabak Core**.

### **2. Strict Technical Constraints (Assignment Rules)**

* **User Authentication & Authorization:** Only authenticated users are allowed to upload, view, and retrieve their files.


* **Strict User Isolation:** A user can *only* retrieve their own files. The backend must verify file ownership via `user_id` before serving any decrypted content.


* **Database Management:** Store user profiles and encrypted file metadata securely in PostgreSQL.

---

### **3. Implementation Blueprint**

#### **Step A: Database Connection (`database.py`)**

```python
import os
from sqlalchemy import create_engine
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/martabak_core")

engine = create_engine(DATABASE_URL)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

```

#### **Step B: SQLAlchemy Models (`models/user.py` & `models/vault_file.py`)**

```python
# models/user.py
from sqlalchemy import Column, Integer, String, DateTime
from datetime import datetime
from database import Base

class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True, index=True)
    username = Column(String(50), unique=True, index=True, nullable=False)
    hashed_password = Column(String(255), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)

# models/vault_file.py
from sqlalchemy import Column, Integer, String, ForeignKey, DateTime
from datetime import datetime
from database import Base

class VaultFile(Base):
    __tablename__ = "vault_files"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    file_type = Column(String(50), nullable=False) # personal_data, id_scan, office_doc, video
    original_filename = Column(String(255), nullable=False)
    encrypted_filepath = Column(String(505), nullable=False)
    cipher_used = Column(String(20), nullable=False) # AES, DES, RC4
    cipher_mode = Column(String(20), nullable=False) # CBC, STREAM
    created_at = Column(DateTime, default=datetime.utcnow)

```

#### **Step C: Vault Router Integration (`routers/vault_router.py`)**

This route handles receiving files from the frontend, invoking Person 1's crypto engine, saving the binary `.enc` file locally, and saving records to PostgreSQL:

```python
from fastapi import APIRouter, UploadFile, File, Form, Depends, HTTPException
from sqlalchemy.orm import Session
from database import get_db
from models.vault_file import VaultFile
from core.cipher_engine import MartabakCipherEngine
import os
import uuid

router = APIRouter(prefix="/api/v1/vault", tags=["Vault"])
STORAGE_DIR = "encrypted_storage"
os.makedirs(STORAGE_DIR, exist_ok=True)

@router.post("/upload")
async def upload_vault_file(
    file: UploadFile = File(...),
    file_type: str = Form(...), # e.g., id_scan, office_doc, video, personal_data
    cipher_choice: str = Form(...), # AES, DES, RC4
    db: Session = Depends(get_db)
):
    # Read file bytes
    file_bytes = await file.read()
    
    try:
        # Encrypt using Crypto Core (Person 1's engine)
        encrypted_data = MartabakCipherEngine.encrypt_data(file_bytes, cipher_choice)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Encryption failed: {str(e)}")
    
    # Save encrypted payload to disk
    file_id_name = f"{uuid.uuid4()}.enc"
    file_path = os.path.join(STORAGE_DIR, file_id_name)
    with open(file_path, "wb") as f:
        f.write(encrypted_data["ciphertext"])
        
    # Save metadata to PostgreSQL (hardcoded user_id=1 for initial MVP test)
    db_file = VaultFile(
        user_id=1, 
        file_type=file_type,
        original_filename=file.filename,
        encrypted_filepath=file_path,
        cipher_used=cipher_choice.upper(),
        cipher_mode=encrypted_data["mode"]
    )
    db.add(db_file)
    db.commit()
    db.refresh(db_file)
    
    return {
        "status": "success",
        "file_id": db_file.id,
        "message": f"Successfully encrypted with {cipher_choice.upper()} and stored securely."
    }

```

---

### **4. Acceptance Criteria (Definition of Done)**

* [ ] FastAPI server starts successfully (`uvicorn main:app --reload`).
* [ ] Database tables (`users`, `vault_files`) migrate and initialize correctly in PostgreSQL.
* [ ] POST `/api/v1/vault/upload` successfully accepts multipart files, processes them, saves the `.enc` block to disk, and commits metadata to the database.
* [ ] Atomic git commits made during feature development.

---

## 🚀 TUGAS 2: SECURE CROSS-USER DATA SHARING EXTENSION

* **Target Teammate:** Person 2 (Backend & Database Developer)
* **Branch to Create:** `feature/backend-sharing-api`
* **Files to Update/Create:** `models/share_request.py`, `models/shared_access.py`, `routers/share_router.py`, `database.py`, `main.py`

### **1. Tugas 2 Context & Objective**

In Tugas 2, the **Martabak Core** backend must expand from single-user vault isolation into a multi-franchisee collaborative access-control system. A franchisee must be able to request access to another user's private data (secret batter recipe, kitchen SOP video, or partner ID scan). The data owner reviews and approves the request, triggering symmetric re-encryption and asymmetric key wrapping (via Person 1's crypto engine), storing the share authorization in the database, and providing the out-of-band cipher package for WhatsApp/Email dispatch.

### **2. Strict Technical Constraints (Tugas 2 Rules)**

* **Multi-Tenant Access Control:** Users cannot download another user's file unless an active, approved `ShareGrant` exists in the database.
* **Asymmetric Public Key Registration:** The backend must store and serve users' RSA Public Keys in PEM format. Private keys remain on the user side (or encrypted with user passphrase).
* **Secure Key Storage in System:** The generated symmetric share key must be stored securely in the system (encrypted at rest in database table `shared_access_grants` or protected via KeyManager).
* **Lifecycle State Machine:** Share requests must follow a strict status cycle: `PENDING` $\rightarrow$ `APPROVED` | `REJECTED` | `REVOKED`. Expired access tokens must be rejected.

### **3. Implementation Blueprint**

#### **Step A: New Database Models (`models/share_request.py` & `models/shared_access.py`)**

```python
# models/share_request.py
from sqlalchemy import Column, Integer, String, ForeignKey, DateTime, Text
from datetime import datetime
from database import Base

class ShareRequest(Base):
    __tablename__ = "share_requests"

    id = Column(Integer, primary_key=True, index=True)
    file_id = Column(Integer, ForeignKey("vault_files.id"), nullable=False)
    requester_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    owner_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    status = Column(String(20), default="PENDING")  # PENDING, APPROVED, REJECTED, REVOKED
    reason = Column(Text, nullable=True)  # Business justification (e.g., "Audit audit outlet Bintaro")
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

# models/shared_access.py
class SharedAccessGrant(Base):
    __tablename__ = "shared_access_grants"

    id = Column(Integer, primary_key=True, index=True)
    share_request_id = Column(Integer, ForeignKey("share_requests.id"), nullable=False)
    file_id = Column(Integer, ForeignKey("vault_files.id"), nullable=False)
    grantee_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    reencrypted_filepath = Column(String(500), nullable=False)
    encrypted_symmetric_key = Column(Text, nullable=False)  # Stored securely in system
    iv_hex = Column(String(64), nullable=True)
    cipher_used = Column(String(20), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    expires_at = Column(DateTime, nullable=True)
```

#### **Step B: User Public Key Schema Extension (`models/user.py`)**

Add public key storage to `models/user.py`:
```python
# Extend User model
public_key_pem = Column(Text, nullable=True)  # RSA Public Key for receiving shared keys
```

#### **Step C: Share API Router (`routers/share_router.py`)**

```python
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from database import get_db
from models.user import User
from models.vault_file import VaultFile
from models.share_request import ShareRequest
from models.shared_access import SharedAccessGrant
from core.auth_security import get_current_user
from core.share_crypto import ShareCryptoManager
from core.key_manager import KeyManager
from core.cipher_engine import MartabakCipherEngine
import os
import uuid

router = APIRouter(prefix="/api/v1/share", tags=["Data Sharing"])
SHARED_STORAGE_DIR = "shared_storage"
os.makedirs(SHARED_STORAGE_DIR, exist_ok=True)

@router.post("/public-key")
def register_public_key(
    public_key_pem: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    current_user.public_key_pem = public_key_pem.strip()
    db.commit()
    return {"status": "success", "message": "Public key registered successfully"}

@router.post("/request")
def create_share_request(
    file_id: int,
    reason: str = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    target_file = db.query(VaultFile).filter(VaultFile.id == file_id).first()
    if not target_file:
        raise HTTPException(status_code=404, detail="File target not found")
    if target_file.user_id == current_user.id:
        raise HTTPException(status_code=400, detail="Cannot request access to your own file")

    req = ShareRequest(
        file_id=target_file.id,
        requester_id=current_user.id,
        owner_id=target_file.user_id,
        reason=reason,
        status="PENDING"
    )
    db.add(req)
    db.commit()
    db.refresh(req)
    return {"status": "success", "request_id": req.id, "message": "Share request submitted"}

@router.post("/requests/{request_id}/approve")
def approve_share_request(
    request_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    req = db.query(ShareRequest).filter(ShareRequest.id == request_id, ShareRequest.owner_id == current_user.id).first()
    if not req or req.status != "PENDING":
        raise HTTPException(status_code=400, detail="Invalid or already processed request")

    requester = db.query(User).filter(User.id == req.requester_id).first()
    if not requester or not requester.public_key_pem:
        raise HTTPException(status_code=400, detail="Requester has not registered an RSA public key")

    target_file = db.query(VaultFile).filter(VaultFile.id == req.file_id).first()
    
    # 1. Decrypt original file using owner's key
    key = KeyManager.load_key(target_file.key_id)
    with open(target_file.encrypted_filepath, "rb") as f:
        ciphertext = f.read()
    iv = bytes.fromhex(target_file.iv_hex) if target_file.iv_hex else None
    original_bytes = MartabakCipherEngine.decrypt_data(ciphertext, key, target_file.cipher_used, iv=iv)

    # 2. Invoke ShareCryptoManager to generate fresh symmetric key & wrap with recipient public key
    package = ShareCryptoManager.create_share_package(
        original_file_bytes=original_bytes,
        cipher_type=target_file.cipher_used,
        recipient_public_key_pem=requester.public_key_pem,
        file_id=target_file.id,
        share_request_id=req.id
    )

    # 3. Store re-encrypted file copy for shared access
    shared_filename = f"share_{uuid.uuid4().hex}.enc"
    shared_path = os.path.join(SHARED_STORAGE_DIR, shared_filename)
    with open(shared_path, "wb") as f:
        f.write(package["reencrypted_ciphertext"])

    # 4. Save grant and update request status
    grant = SharedAccessGrant(
        share_request_id=req.id,
        file_id=target_file.id,
        grantee_id=requester.id,
        reencrypted_filepath=shared_path,
        encrypted_symmetric_key=package["encrypted_symmetric_key"].hex(),
        iv_hex=package["iv_hex"],
        cipher_used=package["cipher_type"]
    )
    req.status = "APPROVED"
    db.add(grant)
    db.commit()

    return {
        "status": "success",
        "message": "Share request approved",
        "armored_oob_package": package["armored_oob_package"],
        "instructions": "Send this armored token to the requester via WhatsApp or Email."
    }
```

### **4. Tugas 2 Acceptance Criteria (Person 2)**

* [ ] Database migrations execute cleanly for `share_requests`, `shared_access_grants`, and `public_key_pem`.
* [ ] Full authorization checks enforce that only the true file owner can approve/reject access requests.
* [ ] Symmetric share key is securely stored in `shared_access_grants` table.
* [ ] Approval endpoint cleanly returns the `MARTABAK-SHARE-` armored token for out-of-band transmission.
* [ ] Atomic git commits documenting database migrations, endpoints, and sharing authorization logic.
