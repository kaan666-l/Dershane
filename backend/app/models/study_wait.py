"""A student who waits for an hour of a teacher that somebody else has."""
import uuid
from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKeyConstraint, Identity, Index, String, func, text
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TenantIsolatedMixin


class StudyWait(TenantIsolatedMixin, Base):
    __tablename__ = "study_waits"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id", "student_id"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["tenant_id", "teacher_id"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"),
        Index("uq_study_waits_once", "tenant_id", "student_id", "teacher_id", "start_datetime", unique=True, postgresql_where=text("outcome IS NULL")),
        Index("ix_study_waits_teacher", "tenant_id", "teacher_id", "start_datetime", postgresql_where=text("outcome IS NULL")),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    position: Mapped[int] = mapped_column(BigInteger, Identity(always=True))
    student_id: Mapped[uuid.UUID]
    teacher_id: Mapped[uuid.UUID]
    subject: Mapped[str] = mapped_column(String(200))
    start_datetime: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    end_datetime: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    offered_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    outcome: Mapped[str | None] = mapped_column(String(8))  # taken, left, missed or passed. Empty while the student waits.
