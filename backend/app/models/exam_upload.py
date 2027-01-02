import uuid
from datetime import date, datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKeyConstraint, SmallInteger, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TenantIsolatedMixin


class ExamUpload(TenantIsolatedMixin, Base):
    """One saved result file. The file itself is not kept, and the record stays after its results are taken back."""
    __tablename__ = "exam_uploads"
    __table_args__ = (
        CheckConstraint("students > 0", name="ck_exam_uploads_students"),
        CheckConstraint("num_nonnulls(withdrawn_at, withdrawn_by, reason) IN (0, 3)", name="ck_exam_uploads_withdrawn"),
        UniqueConstraint("tenant_id", "id", name="uq_exam_uploads_tenant_id"),
        UniqueConstraint("tenant_id", "corrects", name="uq_exam_uploads_corrects"),
        ForeignKeyConstraint(["tenant_id", "corrects"], ["exam_uploads.tenant_id", "exam_uploads.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["tenant_id", "actor_id"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["tenant_id", "withdrawn_by"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"),
    )
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    title: Mapped[str] = mapped_column(String(100))
    exam_date: Mapped[date]
    file_name: Mapped[str | None] = mapped_column(String(120))  # Empty for the result of one student.
    students: Mapped[int] = mapped_column(SmallInteger)
    corrects: Mapped[uuid.UUID | None]  # The upload that this one was saved instead of.
    actor_id: Mapped[uuid.UUID]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.clock_timestamp())
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    withdrawn_by: Mapped[uuid.UUID | None]
    reason: Mapped[str | None] = mapped_column(String(300))
