"""Güvenlik olayları: kim, ne zaman, kimin hesabında, ne yaptı. Satırlar veritabanında değiştirilemez ve silinemez."""
import uuid

from sqlalchemy import Column, DateTime, ForeignKey, ForeignKeyConstraint, Index, String, Uuid, text

from backend.app.database import Base


class SecurityEvent(Base):
    __tablename__ = "security_events"
    __table_args__ = (
        *(ForeignKeyConstraint(["tenant_id", person], ["users.tenant_id", "users.id"])
          for person in ("actor_id", "subject_id", "related_id")),
        Index("ix_security_event_history", "tenant_id", "created_at"),
    )

    id = Column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id = Column(Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    kind = Column(String(32), nullable=False)
    actor_id = Column(Uuid)  # İşlemi yapan. Başarısız girişte boştur: deneyenin kim olduğu bilinmez.
    subject_id = Column(Uuid)  # Etkilenen hesap.
    related_id = Column(Uuid)  # İkinci kişi, örneğin veliye bağlanan öğrenci.
    detail = Column(String(128))  # Yalnız sabit kod veya sayfa kalıbı. Girilen değer, adres veya not içeriği yazılmaz.
    created_at = Column(DateTime(timezone=True), server_default=text("clock_timestamp()"), nullable=False)
