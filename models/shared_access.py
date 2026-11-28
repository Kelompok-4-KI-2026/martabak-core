from datetime import datetime
from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, Text
from database import Base


class SharedAccessGrant(Base):
    __tablename__ = "shared_access_grants"

    id = Column(Integer, primary_key=True, index=True)
    share_request_id = Column(Integer, ForeignKey("share_requests.id"), nullable=False, index=True)
    file_id = Column(Integer, ForeignKey("vault_files.id"), nullable=False, index=True)
    grantee_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    reencrypted_filepath = Column(String(500), nullable=False)
    encrypted_symmetric_key = Column(Text, nullable=False)
    iv_hex = Column(String(64), nullable=True)
    cipher_used = Column(String(20), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    expires_at = Column(DateTime, nullable=True)
