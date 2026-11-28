from datetime import datetime
from typing import Optional
from pydantic import BaseModel


class PublicKeyRegister(BaseModel):
    public_key_pem: str


class KeypairGenerateRequest(BaseModel):
    key_size: int = 2048
    passphrase: Optional[str] = None
    register_public_key: bool = True


class ShareRequestCreate(BaseModel):
    file_id: int
    reason: Optional[str] = None


class ShareApproveRequest(BaseModel):
    expires_in_hours: Optional[int] = None


class ShareUnlockRequest(BaseModel):
    armored_token: str
    private_key_pem: str
    passphrase: Optional[str] = None


class ShareGrantDecryptRequest(BaseModel):
    private_key_pem: str
    passphrase: Optional[str] = None


class CatalogFileOut(BaseModel):
    file_id: int
    owner_id: int
    owner_username: str
    owner_outlet_name: Optional[str] = None
    file_type: str
    original_filename: str
    cipher_used: str
    file_size: Optional[int] = None
    created_at: datetime
    my_request_id: Optional[int] = None
    my_request_status: Optional[str] = None
    my_grant_id: Optional[int] = None


class ShareRequestOut(BaseModel):
    id: int
    file_id: int
    original_filename: str
    file_type: str
    cipher_used: str
    file_size: Optional[int] = None
    requester_id: int
    requester_username: str
    requester_outlet_name: Optional[str] = None
    requester_has_public_key: bool
    owner_id: int
    owner_username: str
    owner_outlet_name: Optional[str] = None
    status: str
    reason: Optional[str] = None
    grant_id: Optional[int] = None
    expires_at: Optional[datetime] = None
    created_at: datetime
    updated_at: Optional[datetime] = None


class SharedAccessGrantOut(BaseModel):
    grant_id: int
    share_request_id: int
    file_id: int
    original_filename: str
    file_type: str
    cipher_used: str
    file_size: Optional[int] = None
    owner_id: int
    owner_username: str
    owner_outlet_name: Optional[str] = None
    request_status: str
    created_at: datetime
    expires_at: Optional[datetime] = None
    is_expired: bool
