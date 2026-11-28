from datetime import datetime
from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, Text
from database import Base


class ShareRequest(Base):
    __tablename__ = "share_requests"

    id = Column(Integer, primary_key=True, index=True)
    file_id = Column(Integer, ForeignKey("vault_files.id"), nullable=False, index=True)
    requester_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    owner_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    status = Column(String(20), default="PENDING", nullable=False)  # PENDING, APPROVED, REJECTED, REVOKED
    reason = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
