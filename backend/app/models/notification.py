from __future__ import annotations

import enum
import uuid

from sqlalchemy import (
    Boolean,
    Enum as SQLEnum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TenantIsolatedMixin, TimestampMixin


class NotificationType(str, enum.Enum):
    # Mevcut Etüt Bildirimleri
    SESSION_BOOKED = "SESSION_BOOKED"
    SESSION_APPROVED = "SESSION_APPROVED"
    SESSION_CANCELLED = "SESSION_CANCELLED"
    REMINDER = "REMINDER"
    SYSTEM = "SYSTEM"
    
    # YENİ: Ödev Bildirimleri
    HOMEWORK_ASSIGNED = "HOMEWORK_ASSIGNED"   # Yeni ödev verildi
    HOMEWORK_MISSING = "HOMEWORK_MISSING"     # Ödev yapılmadı uyarısı
    HOMEWORK_COMPLETED = "HOMEWORK_COMPLETED" # (Opsiyonel) Veliye tebrik
    
    # YENİ: Sınav Bildirimleri (Gelecek modül için şimdiden hazır)
    EXAM_RESULT = "EXAM_RESULT"


class Notification(TimestampMixin, TenantIsolatedMixin, Base):
    """Kullanıcılara gönderilen bildirimlerin veritabanı modeli."""
    __tablename__ = "notifications"

    id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)

    title: Mapped[str] = mapped_column(String(150), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    type: Mapped[NotificationType] = mapped_column(
        SQLEnum(NotificationType, name="notification_type_enum"),
        nullable=False,
        default=NotificationType.SYSTEM,
    )
    is_read: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    # YENİ: Tıklayınca Nereye Gidecek? (Esnek Bağlantı)
    # Örn: reference_type="HOMEWORK", reference_id="<homework_uuid>"
    reference_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    reference_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    # Veliye giden bildirimde hangi çocuktan söz edildiği. Bağ sona erince bildirim de görünmez olur.
    student_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)

    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["users.tenant_id", "users.id"],
            ondelete="CASCADE",
            name="fk_notifications_user_same_tenant",
        ),
        ForeignKeyConstraint(["tenant_id", "student_id"], ["users.tenant_id", "users.id"], ondelete="CASCADE",
                             name="fk_notifications_student_same_tenant"),
        UniqueConstraint("tenant_id", "id", name="uq_notifications_tenant_id_id"),
        Index("ix_notifications_user_read", "tenant_id", "user_id", "is_read"),
    )