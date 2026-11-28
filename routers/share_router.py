from datetime import datetime, timedelta
import hashlib
from pathlib import Path
from typing import List, Optional
import uuid

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from core.asymmetric_engine import AsymmetricEngine
from core.auth_security import get_current_user
from core.cipher_engine import MartabakCipherEngine
from core.key_manager import KeyManager
from core.share_crypto import ShareCryptoManager
from core.storage_client import BUCKET_ENCRYPTED, get_storage
from database import get_db
from models.share_request import ShareRequest
from models.shared_access import SharedAccessGrant
from models.user import User
from models.vault_file import VaultFile
from schemas.share_schema import (
    CatalogFileOut,
    KeypairGenerateRequest,
    PublicKeyRegister,
    ShareApproveRequest,
    SharedAccessGrantOut,
    ShareGrantDecryptRequest,
    ShareRequestCreate,
    ShareRequestOut,
    ShareUnlockRequest,
)

router = APIRouter(prefix="/api/v1/share", tags=["Data Sharing"])


def _get_request_for_owner(db: Session, request_id: int, owner_id: int) -> ShareRequest:
    req = db.query(ShareRequest).filter(ShareRequest.id == request_id).first()
    if not req:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Share request not found",
        )
    if req.owner_id != owner_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the file owner can manage this share request",
        )
    return req


def _verify_active_grant(
    db: Session,
    grant: Optional[SharedAccessGrant],
    grantee_id: int,
) -> tuple[ShareRequest, VaultFile]:
    if not grant or grant.grantee_id != grantee_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: no valid share grant for your account",
        )

    req = db.query(ShareRequest).filter(ShareRequest.id == grant.share_request_id).first()
    if not req or req.status != "APPROVED":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Share access is not active or has been revoked",
        )

    if grant.expires_at is not None and grant.expires_at <= datetime.utcnow():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Share access grant has expired",
        )

    vault_file = db.query(VaultFile).filter(VaultFile.id == grant.file_id).first()
    if not vault_file:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Underlying vault file no longer exists",
        )
    return req, vault_file


def _serialize_share_requests(
    db: Session,
    requests: List[ShareRequest],
) -> List[ShareRequestOut]:
    if not requests:
        return []

    file_ids = {r.file_id for r in requests}
    user_ids = {r.requester_id for r in requests} | {r.owner_id for r in requests}
    req_ids = {r.id for r in requests}

    files_by_id = {
        f.id: f for f in db.query(VaultFile).filter(VaultFile.id.in_(file_ids)).all()
    }
    users_by_id = {
        u.id: u for u in db.query(User).filter(User.id.in_(user_ids)).all()
    }
    grants_by_req_id = {
        g.share_request_id: g
        for g in db.query(SharedAccessGrant)
        .filter(SharedAccessGrant.share_request_id.in_(req_ids))
        .all()
    }

    output: List[ShareRequestOut] = []
    for req in requests:
        vf = files_by_id.get(req.file_id)
        requester = users_by_id.get(req.requester_id)
        owner = users_by_id.get(req.owner_id)
        grant = grants_by_req_id.get(req.id)
        if not vf or not requester or not owner:
            continue

        output.append(
            ShareRequestOut(
                id=req.id,
                file_id=req.file_id,
                original_filename=vf.original_filename,
                file_type=vf.file_type,
                cipher_used=vf.cipher_used,
                file_size=vf.file_size,
                requester_id=req.requester_id,
                requester_username=requester.username,
                requester_outlet_name=requester.outlet_name,
                requester_has_public_key=bool(requester.public_key_pem),
                owner_id=req.owner_id,
                owner_username=owner.username,
                owner_outlet_name=owner.outlet_name,
                status=req.status,
                reason=req.reason,
                grant_id=grant.id if grant else None,
                expires_at=grant.expires_at if grant else None,
                created_at=req.created_at,
                updated_at=req.updated_at,
            )
        )
    return output


def _build_decrypted_response(
    plaintext: bytes,
    original_filename: str,
    cipher_used: str,
) -> Response:
    safe_filename = Path(original_filename).name
    digest = hashlib.sha256(plaintext).hexdigest()
    return Response(
        content=plaintext,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f'attachment; filename="{safe_filename}"',
            "X-Cipher-Used": cipher_used,
            "X-Content-SHA256": digest,
        },
    )


@router.post("/public-key")
def register_public_key(
    payload: Optional[PublicKeyRegister] = Body(default=None),
    public_key_pem: Optional[str] = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    pem = payload.public_key_pem if payload is not None else public_key_pem
    if not pem or not AsymmetricEngine.validate_public_key(pem):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid RSA public key PEM (minimum 2048-bit public key required; never upload a private key)",
        )

    current_user.public_key_pem = pem.strip()
    db.commit()
    return {"status": "success", "message": "Public key registered successfully"}


@router.get("/public-key")
def get_my_public_key(current_user: User = Depends(get_current_user)):
    return {
        "has_public_key": bool(current_user.public_key_pem),
        "public_key_pem": current_user.public_key_pem,
    }


@router.post("/generate-keypair")
def generate_rsa_keypair(
    payload: Optional[KeypairGenerateRequest] = Body(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    opts = payload or KeypairGenerateRequest()
    try:
        keypair = AsymmetricEngine.generate_keypair(
            key_size=opts.key_size,
            passphrase=opts.passphrase,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    if opts.register_public_key:
        current_user.public_key_pem = keypair["public_key_pem"].strip()
        db.commit()

    return {
        "status": "success",
        "key_size": keypair["key_size"],
        "public_key_pem": keypair["public_key_pem"],
        "private_key_pem": keypair["private_key_pem"],
        "public_key_registered": opts.register_public_key,
        "warning": "Save your private key securely. Martabak Core never stores your RSA private key.",
    }


@router.get("/catalog", response_model=List[CatalogFileOut])
def list_shareable_catalog(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    other_files = (
        db.query(VaultFile)
        .filter(VaultFile.user_id != current_user.id)
        .order_by(VaultFile.created_at.desc())
        .all()
    )
    if not other_files:
        return []

    owner_ids = {f.user_id for f in other_files}
    file_ids = {f.id for f in other_files}

    owners_by_id = {
        u.id: u for u in db.query(User).filter(User.id.in_(owner_ids)).all()
    }
    my_requests = (
        db.query(ShareRequest)
        .filter(
            ShareRequest.requester_id == current_user.id,
            ShareRequest.file_id.in_(file_ids),
        )
        .order_by(ShareRequest.id.desc())
        .all()
    )
    latest_req_by_file = {}
    for req in my_requests:
        latest_req_by_file.setdefault(req.file_id, req)

    req_ids = {r.id for r in latest_req_by_file.values()}
    grants_by_req_id = (
        {
            g.share_request_id: g
            for g in db.query(SharedAccessGrant)
            .filter(SharedAccessGrant.share_request_id.in_(req_ids))
            .all()
        }
        if req_ids
        else {}
    )

    catalog: List[CatalogFileOut] = []
    for vf in other_files:
        owner = owners_by_id.get(vf.user_id)
        if not owner:
            continue
        req = latest_req_by_file.get(vf.id)
        grant = grants_by_req_id.get(req.id) if req else None
        catalog.append(
            CatalogFileOut(
                file_id=vf.id,
                owner_id=owner.id,
                owner_username=owner.username,
                owner_outlet_name=owner.outlet_name,
                file_type=vf.file_type,
                original_filename=vf.original_filename,
                cipher_used=vf.cipher_used,
                file_size=vf.file_size,
                created_at=vf.created_at,
                my_request_id=req.id if req else None,
                my_request_status=req.status if req else None,
                my_grant_id=grant.id if grant else None,
            )
        )
    return catalog


@router.post("/request")
def create_share_request(
    payload: Optional[ShareRequestCreate] = Body(default=None),
    file_id: Optional[int] = Query(default=None),
    reason: Optional[str] = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    target_file_id = payload.file_id if payload is not None else file_id
    req_reason = payload.reason if payload is not None else reason
    if target_file_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="file_id is required",
        )

    target_file = db.query(VaultFile).filter(VaultFile.id == target_file_id).first()
    if not target_file:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="File target not found",
        )
    if target_file.user_id == current_user.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot request access to your own file",
        )

    existing_pending = (
        db.query(ShareRequest)
        .filter(
            ShareRequest.file_id == target_file.id,
            ShareRequest.requester_id == current_user.id,
            ShareRequest.status == "PENDING",
        )
        .first()
    )
    if existing_pending:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A pending share request already exists for this file",
        )

    req = ShareRequest(
        file_id=target_file.id,
        requester_id=current_user.id,
        owner_id=target_file.user_id,
        reason=req_reason.strip() if req_reason else None,
        status="PENDING",
    )
    db.add(req)
    db.commit()
    db.refresh(req)
    return {
        "status": "success",
        "request_id": req.id,
        "message": "Share request submitted",
    }


@router.get("/requests/incoming", response_model=List[ShareRequestOut])
def list_incoming_requests(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    requests = (
        db.query(ShareRequest)
        .filter(ShareRequest.owner_id == current_user.id)
        .order_by(ShareRequest.created_at.desc(), ShareRequest.id.desc())
        .all()
    )
    return _serialize_share_requests(db, requests)


@router.get("/requests/outgoing", response_model=List[ShareRequestOut])
def list_outgoing_requests(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    requests = (
        db.query(ShareRequest)
        .filter(ShareRequest.requester_id == current_user.id)
        .order_by(ShareRequest.created_at.desc(), ShareRequest.id.desc())
        .all()
    )
    return _serialize_share_requests(db, requests)


@router.post("/requests/{request_id}/approve")
def approve_share_request(
    request_id: int,
    payload: Optional[ShareApproveRequest] = Body(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    req = _get_request_for_owner(db, request_id, current_user.id)
    if req.status != "PENDING":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or already processed request",
        )

    expires_at = None
    if payload and payload.expires_in_hours is not None:
        if payload.expires_in_hours <= 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="expires_in_hours must be positive",
            )
        expires_at = datetime.utcnow() + timedelta(hours=payload.expires_in_hours)

    requester = db.query(User).filter(User.id == req.requester_id).first()
    if not requester or not AsymmetricEngine.validate_public_key(requester.public_key_pem or ""):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Requester has not registered a valid RSA public key",
        )

    target_file = db.query(VaultFile).filter(VaultFile.id == req.file_id).first()
    if not target_file:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Target vault file not found",
        )

    # 1. Load & decrypt owner's original asset
    try:
        ciphertext = get_storage().download(
            BUCKET_ENCRYPTED, target_file.encrypted_filepath
        )
    except FileNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Encrypted storage file is missing.",
        )

    try:
        owner_key = KeyManager.load_key(target_file.key_id)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Unable to retrieve encryption key: {exc}",
        )

    iv = bytes.fromhex(target_file.iv_hex) if target_file.iv_hex else None
    try:
        original_bytes = MartabakCipherEngine.decrypt_data(
            ciphertext=ciphertext,
            key=owner_key,
            cipher_type=target_file.cipher_used,
            iv=iv,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to decrypt source file for sharing: {exc}",
        )

    # 2. Re-encrypt under a fresh ephemeral symmetric key & wrap with recipient RSA public key
    package = ShareCryptoManager.create_share_package(
        original_file_bytes=original_bytes,
        cipher_type=target_file.cipher_used,
        recipient_public_key_pem=requester.public_key_pem,
        file_id=target_file.id,
        share_request_id=req.id,
    )

    # 3. Persist re-encrypted copy via configured storage backend (Supabase in prod)
    shared_filename = f"share_{uuid.uuid4().hex}.enc"
    get_storage().upload(
        BUCKET_ENCRYPTED, shared_filename, package["reencrypted_ciphertext"]
    )

    # 4. Store RSA-wrapped share key & grant metadata; never store raw symmetric key in DB
    grant = SharedAccessGrant(
        share_request_id=req.id,
        file_id=target_file.id,
        grantee_id=requester.id,
        reencrypted_filepath=shared_filename,
        encrypted_symmetric_key=package["encrypted_symmetric_key"].hex(),
        iv_hex=package["iv_hex"],
        cipher_used=package["cipher_type"],
        expires_at=expires_at,
    )
    req.status = "APPROVED"
    db.add(grant)
    db.commit()
    db.refresh(grant)

    return {
        "status": "success",
        "grant_id": grant.id,
        "request_id": req.id,
        "message": "Share request approved",
        "armored_oob_package": package["armored_oob_package"],
        "expires_at": grant.expires_at.isoformat() if grant.expires_at else None,
        "instructions": "Send this armored token to the requester via WhatsApp or Email.",
    }


@router.post("/requests/{request_id}/reject")
def reject_share_request(
    request_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    req = _get_request_for_owner(db, request_id, current_user.id)
    if req.status != "PENDING":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or already processed request",
        )

    req.status = "REJECTED"
    db.commit()
    return {
        "status": "success",
        "request_id": req.id,
        "message": "Share request rejected",
    }


@router.post("/requests/{request_id}/revoke")
def revoke_share_request(
    request_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    req = _get_request_for_owner(db, request_id, current_user.id)
    if req.status != "APPROVED":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only approved share requests can be revoked",
        )

    req.status = "REVOKED"
    grants = (
        db.query(SharedAccessGrant)
        .filter(SharedAccessGrant.share_request_id == req.id)
        .all()
    )
    for grant in grants:
        try:
            get_storage().delete(BUCKET_ENCRYPTED, grant.reencrypted_filepath)
        except Exception:
            pass

    db.commit()
    return {
        "status": "success",
        "request_id": req.id,
        "message": "Share access revoked",
    }


@router.get("/grants", response_model=List[SharedAccessGrantOut])
def list_my_shared_grants(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    grants = (
        db.query(SharedAccessGrant)
        .filter(SharedAccessGrant.grantee_id == current_user.id)
        .order_by(SharedAccessGrant.created_at.desc(), SharedAccessGrant.id.desc())
        .all()
    )
    if not grants:
        return []

    req_ids = {g.share_request_id for g in grants}
    file_ids = {g.file_id for g in grants}

    reqs_by_id = {
        r.id: r for r in db.query(ShareRequest).filter(ShareRequest.id.in_(req_ids)).all()
    }
    files_by_id = {
        f.id: f for f in db.query(VaultFile).filter(VaultFile.id.in_(file_ids)).all()
    }
    owner_ids = {f.user_id for f in files_by_id.values()}
    owners_by_id = {
        u.id: u for u in db.query(User).filter(User.id.in_(owner_ids)).all()
    }

    now = datetime.utcnow()
    result: List[SharedAccessGrantOut] = []
    for grant in grants:
        req = reqs_by_id.get(grant.share_request_id)
        vf = files_by_id.get(grant.file_id)
        if not req or not vf:
            continue
        owner = owners_by_id.get(vf.user_id)
        if not owner:
            continue
        is_expired = grant.expires_at is not None and grant.expires_at <= now
        result.append(
            SharedAccessGrantOut(
                grant_id=grant.id,
                share_request_id=grant.share_request_id,
                file_id=grant.file_id,
                original_filename=vf.original_filename,
                file_type=vf.file_type,
                cipher_used=grant.cipher_used,
                file_size=vf.file_size,
                owner_id=owner.id,
                owner_username=owner.username,
                owner_outlet_name=owner.outlet_name,
                request_status=req.status,
                created_at=grant.created_at,
                expires_at=grant.expires_at,
                is_expired=is_expired,
            )
        )
    return result


@router.post("/unlock")
def unlock_shared_file(
    payload: ShareUnlockRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Decrypt a shared file using the out-of-band armored token received via
    WhatsApp/Email and the recipient's RSA private key.
    """
    try:
        unwrapped = ShareCryptoManager.unpack_and_decrypt_key(
            payload.armored_token,
            payload.private_key_pem,
            passphrase=payload.passphrase,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Failed to unwrap share token: {exc}",
        )

    grant = (
        db.query(SharedAccessGrant)
        .filter(
            SharedAccessGrant.share_request_id == unwrapped["share_request_id"],
            SharedAccessGrant.file_id == unwrapped["file_id"],
            SharedAccessGrant.grantee_id == current_user.id,
        )
        .first()
    )
    _, vault_file = _verify_active_grant(db, grant, current_user.id)

    try:
        reencrypted_ciphertext = get_storage().download(
            BUCKET_ENCRYPTED, grant.reencrypted_filepath
        )
    except FileNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Shared encrypted payload is missing.",
        )

    try:
        decrypted = ShareCryptoManager.decrypt_shared_payload(
            reencrypted_ciphertext=reencrypted_ciphertext,
            armored_text=payload.armored_token,
            recipient_private_key_pem=payload.private_key_pem,
            passphrase=payload.passphrase,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Shared payload decryption failed: {exc}",
        )

    return _build_decrypted_response(
        plaintext=decrypted["plaintext"],
        original_filename=vault_file.original_filename,
        cipher_used=decrypted["cipher_type"],
    )


@router.post("/grants/{grant_id}/download")
def download_granted_shared_file(
    grant_id: int,
    payload: ShareGrantDecryptRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Decrypt an authorized shared file directly by grant ID using the wrapped
    symmetric key stored in ``shared_access_grants`` and the grantee's RSA private key.
    """
    grant = db.query(SharedAccessGrant).filter(SharedAccessGrant.id == grant_id).first()
    if not grant:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Share grant not found",
        )

    _, vault_file = _verify_active_grant(db, grant, current_user.id)

    try:
        wrapped_key = bytes.fromhex(grant.encrypted_symmetric_key)
        symmetric_key = AsymmetricEngine.decrypt_with_private_key(
            wrapped_key,
            payload.private_key_pem,
            passphrase=payload.passphrase,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unable to unwrap grant symmetric key: {exc}",
        )

    try:
        reencrypted_ciphertext = get_storage().download(
            BUCKET_ENCRYPTED, grant.reencrypted_filepath
        )
    except FileNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Shared encrypted payload is missing.",
        )

    iv = bytes.fromhex(grant.iv_hex) if grant.iv_hex else None
    try:
        plaintext = MartabakCipherEngine.decrypt_data(
            ciphertext=reencrypted_ciphertext,
            key=symmetric_key,
            cipher_type=grant.cipher_used,
            iv=iv,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Shared payload decryption failed: {exc}",
        )

    return _build_decrypted_response(
        plaintext=plaintext,
        original_filename=vault_file.original_filename,
        cipher_used=grant.cipher_used,
    )
