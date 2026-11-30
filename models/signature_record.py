from datetime import datetime
from sqlalchemy import Column, DateTime, ForeignKey, Integer, String
from database import Base


class SignatureRecord(Base):
    """
    Audit trail for PDF digital signatures issued via Martabak Core (Tugas 3).
    Never stores private key material — only public key fingerprint and
    document SHA-256 hash.
    """

    __tablename__ = "signature_records"

    id = Column(Integer, primary_key=True, index=True)
    signer_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    vault_file_id = Column(Integer, ForeignKey("vault_files.id"), nullable=True)
    original_filename = Column(String(255), nullable=False)
    signed_filename = Column(String(255), nullable=False)
    document_sha256 = Column(String(64), nullable=False, index=True)
    signer_key_fingerprint = Column(String(128), nullable=False)
    reason = Column(String(255), nullable=True)
    location = Column(String(255), nullable=True)
    subfilter = Column(String(64), nullable=False, default="adbe.pkcs7.detached")
    signed_at = Column(DateTime, default=datetime.utcnow)
