"""Uygulamanın dışına gönderilen iletinin sonucu. İletinin metni ve alıcının adresi saklanmaz."""
import uuid

from sqlalchemy import CheckConstraint, Column, DateTime, ForeignKey, ForeignKeyConstraint, Index, String, Uuid, text

from backend.app.database import Base


class Delivery(Base):
    __tablename__ = "deliveries"
    __table_args__ = (
        CheckConstraint("channel IN ('mail', 'push')", name="ck_delivery_channel"),
        ForeignKeyConstraint(["tenant_id", "user_id"], ["users.tenant_id", "users.id"], ondelete="CASCADE"),
        Index("ix_deliveries_tenant_created", "tenant_id", "created_at"),
    )

    id = Column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id = Column(Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    user_id = Column(Uuid, nullable=False)
    channel = Column(String(5), nullable=False)
    title = Column(String(200), nullable=False)
    error = Column(String(300))  # Boşsa ileti karşı sunucuya teslim edildi.
    created_at = Column(DateTime(timezone=True), server_default=text("clock_timestamp()"), nullable=False)
