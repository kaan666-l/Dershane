"""
Cihaz Token Modeli (`app/models/device_token.py`)
================================================================
Mobil ve web cihazların FCM (Firebase Cloud Messaging) token'larını saklar.
"""

import uuid
from datetime import datetime, timezone
from sqlalchemy import Column, String, ForeignKey, DateTime
from sqlalchemy.dialects.postgresql import UUID

from backend.app.database import Base


class DeviceToken(Base):
    __tablename__ = "device_tokens"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    fcm_token = Column(String, unique=True, nullable=False, index=True)
    session_id = Column(UUID(as_uuid=True))  # Bildirimi alan cihazın oturumu. Oturum kapatılınca kayıt silinir.
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))