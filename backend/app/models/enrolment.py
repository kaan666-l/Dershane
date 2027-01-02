"""Öğrencinin kayıt veya ayrılma dosyası. İşlemler açıldığı gündeki listeden kopyalanır, liste sonradan değişse de dosya değişmez."""
import uuid

from sqlalchemy import CheckConstraint, Column, Date, DateTime, ForeignKey, ForeignKeyConstraint, Index, String, Uuid, text
from sqlalchemy.dialects.postgresql import JSONB

from backend.app.database import Base


class EnrolmentFile(Base):
    __tablename__ = "enrolment_files"
    __table_args__ = (
        CheckConstraint("kind IN ('join', 'leave')", name="ck_enrolment_kind"),
        CheckConstraint("jsonb_typeof(steps) = 'array' AND jsonb_array_length(steps) > 0", name="ck_enrolment_steps"),
        *(ForeignKeyConstraint(["tenant_id", column], ["users.tenant_id", "users.id"], ondelete="RESTRICT")
          for column in ("student_id", "created_by")),
        Index("uq_enrolment_open", "tenant_id", "student_id", "kind", unique=True, postgresql_where=text("finished_at IS NULL")),
        Index("ix_enrolment_student", "tenant_id", "student_id", "created_at"),
    )

    id = Column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id = Column(Uuid, ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False)
    student_id = Column(Uuid, nullable=False)
    kind = Column(String(5), nullable=False)
    on_date = Column(Date, nullable=False)            # Kaydın veya ayrılmanın günü.
    steps = Column(JSONB, nullable=False)             # [{title, source, official, state, at, by}]
    finished_at = Column(DateTime(timezone=True))     # Bekleyen işlem kalmadığında dolar.
    created_by = Column(Uuid, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=text("clock_timestamp()"), nullable=False)
