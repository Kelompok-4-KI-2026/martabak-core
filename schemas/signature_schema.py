from datetime import datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel


class KeyStatusOut(BaseModel):
    has_keypair: bool
    key_bits: Optional[int] = None
    public_key_fingerprint: Optional[str] = None
    public_key_pem: Optional[str] = None
    username: str
    full_name: Optional[str] = None
    outlet_name: Optional[str] = None


class SignatureRecordOut(BaseModel):
    id: int
    signer_id: int
    vault_file_id: Optional[int] = None
    original_filename: str
    signed_filename: str
    document_sha256: str
    signer_key_fingerprint: str
    reason: Optional[str] = None
    location: Optional[str] = None
    subfilter: str
    signed_at: datetime

    class Config:
        from_attributes = True


class RegisteredSignerInfo(BaseModel):
    user_id: int
    username: str
    full_name: Optional[str] = None
    outlet_name: Optional[str] = None


class VerifySignatureOut(BaseModel):
    is_valid: bool
    status: str
    message: str
    signature_count: int = 0
    byte_range: Optional[List[int]] = None
    covers_whole_document: Optional[bool] = None
    wraps_contents_tightly: Optional[bool] = None
    trailing_unsigned_bytes: Optional[int] = None
    digest_match: Optional[bool] = None
    signature_valid: Optional[bool] = None
    certificate_signature_valid: Optional[bool] = None
    expected_key_match: Optional[bool] = None
    document_sha256: Optional[str] = None
    embedded_sha256: Optional[str] = None
    digest_algorithm: Optional[str] = None
    signature_algorithm: Optional[str] = None
    subfilter: Optional[str] = None
    signer_name: Optional[str] = None
    signer_subject: Optional[Dict[str, Any]] = None
    reason: Optional[str] = None
    location: Optional[str] = None
    signing_time: Optional[str] = None
    public_key_bits: Optional[int] = None
    public_key_fingerprint: Optional[str] = None
    registered_signer: Optional[RegisteredSignerInfo] = None
