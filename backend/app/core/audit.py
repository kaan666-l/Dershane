import uuid
from sqlalchemy import Column, String, Text
from backend.app.database import Base
from backend.app.models.base import TenantIsolatedMixin, TimestampMixin

class AuditLog(Base, TenantIsolatedMixin, TimestampMixin):
    __tablename__ = "audit_logs"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String(36), nullable=True)
    action = Column(String(50), nullable=False) # POST, PUT, DELETE vb.
    path = Column(String(255), nullable=False)
    detail = Column(Text, nullable=True)