"""
routers/signature_router.py
===========================
API endpoints for Tugas 3: PDF Digital Signature & Verification.

Endpoints
---------
* ``GET  /api/v1/signature/key-status``         — Check if current user has an RSA keypair registered.
* ``POST /api/v1/signature/sign``               — Sign an uploaded PDF with user's RSA private key.
* ``POST /api/v1/signature/sign-vault/{file_id}`` — Sign an existing PDF stored in user's Vault.
* ``POST /api/v1/signature/verify``             — Public/authenticated verification of any signed PDF.
* ``GET  /api/v1/signature/history``            — Audit trail of PDFs signed by current user.
"""

from __future__ import annotations

import hmac
from pathlib import Path
from typing import List, Optional
import uuid

from Crypto.PublicKey import RSA
from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Response,
    UploadFile,
    status,
)
from sqlalchemy.orm import Session

from core.asymmetric_engine import AsymmetricEngine
from core.asn1_der import public_key_fingerprint_sha256
from core.auth_security import get_current_user
from core.cipher_engine import MartabakCipherEngine
from core.key_manager import KeyManager
from core.pdf_signer import sign_pdf_bytes, verify_pdf_signature
from core.storage_client import BUCKET_ENCRYPTED, get_storage
from database import get_db
from models.signature_record import SignatureRecord
from models.user import User
from models.vault_file import VaultFile
from schemas.signature_schema import (
    KeyStatusOut,
    RegisteredSignerInfo,
    SignatureRecordOut,
    VerifySignatureOut,
)

router = APIRouter(prefix="/api/v1/signature", tags=["PDF Digital Signature"])

ALLOWED_CIPHERS = {"AES", "DES", "RC4"}


def _build_signed_filename(original_filename: str) -> str:
    safe_name = Path(original_filename or "document.pdf").name
    stem = Path(safe_name).stem or "document"
    if stem.endswith("_signed"):
        return f"{stem}.pdf"
    return f"{stem}_signed.pdf"


def _verify_private_key_matches_account(
    current_user: User,
    private_key_pem: str,
    passphrase: Optional[str],
) -> None:
    """
    Enforce that:
    1. The user has an active RSA public key registered on their account.
    2. The supplied private key mathematically corresponds to that public key.
    """
    if not current_user.public_key_pem:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Anda belum memiliki pasangan kunci RSA terdaftar. "
                "Silakan bangkitkan pasangan kunci RSA terlebih dahulu."
            ),
        )

    try:
        priv_key = AsymmetricEngine._import_rsa_key(private_key_pem, passphrase=passphrase)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    if not priv_key.has_private():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Kunci yang dimasukkan bukan RSA Private Key.",
        )

    supplied_pub_pem = priv_key.public_key().export_key(format="PEM").decode("utf-8")
    supplied_fp = public_key_fingerprint_sha256(supplied_pub_pem)
    registered_fp = public_key_fingerprint_sha256(current_user.public_key_pem)

    if not hmac.compare_digest(supplied_fp, registered_fp):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Kunci privat RSA tidak cocok dengan kunci publik yang terdaftar pada akun Anda. "
                "Pastikan Anda menggunakan file .pem yang sesuai."
            ),
        )


def _save_signed_pdf_to_vault(
    db: Session,
    current_user: User,
    signed_pdf_bytes: bytes,
    signed_filename: str,
    cipher_choice: str,
) -> VaultFile:
    cipher_clean = (cipher_choice or "AES").strip().upper()
    if cipher_clean not in ALLOWED_CIPHERS:
        cipher_clean = "AES"

    encrypted_result = MartabakCipherEngine.encrypt_data(signed_pdf_bytes, cipher_clean)
    key_id = str(uuid.uuid4())
    KeyManager.save_key(encrypted_result["key"], key_id)

    enc_filename = f"{uuid.uuid4()}.enc"
    get_storage().upload(BUCKET_ENCRYPTED, enc_filename, encrypted_result["ciphertext"])

    iv_hex = encrypted_result["iv"].hex() if encrypted_result.get("iv") else None
    db_file = VaultFile(
        user_id=current_user.id,
        file_type="office_doc",
        original_filename=signed_filename,
        encrypted_filepath=enc_filename,
        cipher_used=cipher_clean,
        cipher_mode=encrypted_result["mode"],
        key_id=key_id,
        iv_hex=iv_hex,
        file_size=len(signed_pdf_bytes),
    )
    db.add(db_file)
    db.flush()
    return db_file


def _lookup_registered_signer(
    db: Session, fingerprint: Optional[str]
) -> Optional[RegisteredSignerInfo]:
    if not fingerprint:
        return None
    users_with_keys = db.query(User).filter(User.public_key_pem.isnot(None)).all()
    for user in users_with_keys:
        try:
            user_fp = public_key_fingerprint_sha256(user.public_key_pem)
            if hmac.compare_digest(user_fp, fingerprint):
                return RegisteredSignerInfo(
                    user_id=user.id,
                    username=user.username,
                    full_name=user.full_name,
                    outlet_name=user.outlet_name,
                )
        except Exception:
            continue
    return None


@router.get("/key-status", response_model=KeyStatusOut)
def get_signature_key_status(current_user: User = Depends(get_current_user)):
    """Check whether the authenticated user has an RSA public key registered."""
    has_key = bool(current_user.public_key_pem)
    key_bits = None
    fingerprint = None

    if has_key:
        try:
            key_obj = RSA.import_key(current_user.public_key_pem)
            key_bits = key_obj.size_in_bits()
            fingerprint = public_key_fingerprint_sha256(current_user.public_key_pem)
        except Exception:
            has_key = False

    return KeyStatusOut(
        has_keypair=has_key,
        key_bits=key_bits,
        public_key_fingerprint=fingerprint,
        public_key_pem=current_user.public_key_pem if has_key else None,
        username=current_user.username,
        full_name=current_user.full_name,
        outlet_name=current_user.outlet_name,
    )


@router.post("/sign")
async def sign_uploaded_pdf(
    file: UploadFile = File(...),
    private_key_pem: str = Form(...),
    passphrase: Optional[str] = Form(default=None),
    reason: str = Form(default="Dokumen resmi ditandatangani melalui Martabak Core"),
    location: str = Form(default="Martabak Core Vault"),
    save_to_vault: bool = Form(default=False),
    cipher_choice: str = Form(default="AES"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Sign an uploaded PDF and embed a PKCS#7/CMS detached signature directly inside it."""
    _verify_private_key_matches_account(current_user, private_key_pem, passphrase or None)

    pdf_bytes = await file.read()
    if not pdf_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File PDF yang diunggah kosong.",
        )
    if not pdf_bytes.startswith(b"%PDF-"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File yang diunggah bukan dokumen PDF yang valid (%PDF- header tidak ditemukan).",
        )

    signer_display = current_user.full_name or current_user.username
    try:
        result = sign_pdf_bytes(
            pdf_bytes=pdf_bytes,
            private_key_pem=private_key_pem,
            passphrase=passphrase or None,
            signer_name=signer_display,
            signer_outlet=current_user.outlet_name,
            reason=reason.strip() or "Dokumen resmi ditandatangani melalui Martabak Core",
            location=location.strip() or (current_user.outlet_name or "Martabak Core Vault"),
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    original_name = Path(file.filename or "document.pdf").name
    signed_name = _build_signed_filename(original_name)

    vault_file_id: Optional[int] = None
    if save_to_vault:
        saved_vf = _save_signed_pdf_to_vault(
            db=db,
            current_user=current_user,
            signed_pdf_bytes=result["signed_pdf_bytes"],
            signed_filename=signed_name,
            cipher_choice=cipher_choice,
        )
        vault_file_id = saved_vf.id

    record = SignatureRecord(
        signer_id=current_user.id,
        vault_file_id=vault_file_id,
        original_filename=original_name,
        signed_filename=signed_name,
        document_sha256=result["document_sha256"],
        signer_key_fingerprint=result["signer_fingerprint"],
        reason=reason.strip() or None,
        location=location.strip() or None,
        subfilter=result["subfilter"],
    )
    db.add(record)
    db.commit()

    headers = {
        "Content-Disposition": f'attachment; filename="{signed_name}"',
        "X-Document-SHA256": result["document_sha256"],
        "X-Signer-Fingerprint": result["signer_fingerprint"],
        "X-Signature-SubFilter": result["subfilter"],
        "X-ByteRange": " ".join(str(x) for x in result["byte_range"]),
    }
    if vault_file_id is not None:
        headers["X-Vault-File-Id"] = str(vault_file_id)

    return Response(
        content=result["signed_pdf_bytes"],
        media_type="application/pdf",
        headers=headers,
    )


@router.post("/sign-vault/{file_id}")
def sign_vault_pdf(
    file_id: int,
    private_key_pem: str = Form(...),
    passphrase: Optional[str] = Form(default=None),
    reason: str = Form(default="Dokumen brankas ditandatangani melalui Martabak Core"),
    location: str = Form(default="Martabak Core Vault"),
    save_to_vault: bool = Form(default=False),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Decrypt a PDF already stored in the user's Vault, sign it, and return the signed PDF."""
    _verify_private_key_matches_account(current_user, private_key_pem, passphrase or None)

    file_record = (
        db.query(VaultFile)
        .filter(VaultFile.id == file_id, VaultFile.user_id == current_user.id)
        .first()
    )
    if not file_record:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Berkas tidak ditemukan di brankas Anda.",
        )

    try:
        ciphertext = get_storage().download(BUCKET_ENCRYPTED, file_record.encrypted_filepath)
        sym_key = KeyManager.load_key(file_record.key_id)
        iv = bytes.fromhex(file_record.iv_hex) if file_record.iv_hex else None
        pdf_bytes = MartabakCipherEngine.decrypt_data(
            ciphertext=ciphertext,
            key=sym_key,
            cipher_type=file_record.cipher_used,
            iv=iv,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Gagal mendekripsi berkas brankas: {exc}",
        )

    if not pdf_bytes.startswith(b"%PDF-"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Berkas brankas yang dipilih bukan dokumen PDF.",
        )

    signer_display = current_user.full_name or current_user.username
    try:
        result = sign_pdf_bytes(
            pdf_bytes=pdf_bytes,
            private_key_pem=private_key_pem,
            passphrase=passphrase or None,
            signer_name=signer_display,
            signer_outlet=current_user.outlet_name,
            reason=reason.strip() or "Dokumen brankas ditandatangani melalui Martabak Core",
            location=location.strip() or (current_user.outlet_name or "Martabak Core Vault"),
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    signed_name = _build_signed_filename(file_record.original_filename)
    vault_file_id: Optional[int] = file_record.id
    if save_to_vault:
        saved_vf = _save_signed_pdf_to_vault(
            db=db,
            current_user=current_user,
            signed_pdf_bytes=result["signed_pdf_bytes"],
            signed_filename=signed_name,
            cipher_choice=file_record.cipher_used,
        )
        vault_file_id = saved_vf.id

    record = SignatureRecord(
        signer_id=current_user.id,
        vault_file_id=vault_file_id,
        original_filename=file_record.original_filename,
        signed_filename=signed_name,
        document_sha256=result["document_sha256"],
        signer_key_fingerprint=result["signer_fingerprint"],
        reason=reason.strip() or None,
        location=location.strip() or None,
        subfilter=result["subfilter"],
    )
    db.add(record)
    db.commit()

    return Response(
        content=result["signed_pdf_bytes"],
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{signed_name}"',
            "X-Document-SHA256": result["document_sha256"],
            "X-Signer-Fingerprint": result["signer_fingerprint"],
            "X-Signature-SubFilter": result["subfilter"],
        },
    )


@router.post("/verify", response_model=VerifySignatureOut)
async def verify_uploaded_pdf(
    file: UploadFile = File(...),
    expected_public_key_pem: Optional[str] = Form(default=None),
    db: Session = Depends(get_db),
):
    """
    Publicly accessible endpoint allowing both authenticated users and external
    third parties to verify an embedded PDF digital signature and detect tampering.
    """
    pdf_bytes = await file.read()
    if not pdf_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File yang diunggah kosong.",
        )

    expected_pub = (expected_public_key_pem or "").strip() or None
    if expected_pub and not AsymmetricEngine.validate_public_key(expected_pub):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Format kunci publik PEM pembanding tidak valid (harus RSA >= 2048-bit).",
        )

    result = verify_pdf_signature(pdf_bytes, expected_public_key_pem=expected_pub)
    registered_signer = _lookup_registered_signer(db, result.get("public_key_fingerprint"))

    # Remove raw public_key_pem from response payload if not needed in schema
    result.pop("public_key_pem", None)
    return VerifySignatureOut(**result, registered_signer=registered_signer)


@router.get("/history", response_model=List[SignatureRecordOut])
def get_signature_history(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List PDF signature audit history for the authenticated user."""
    return (
        db.query(SignatureRecord)
        .filter(SignatureRecord.signer_id == current_user.id)
        .order_by(SignatureRecord.signed_at.desc())
        .limit(50)
        .all()
    )
