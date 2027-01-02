import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKeyConstraint, Index, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TenantIsolatedMixin


class LessonMark(TenantIsolatedMixin, Base):
    """One student in one hour of a weekly lesson. The hour is written here, so a later timetable does not change it."""
    __tablename__ = "lesson_marks"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    student_id: Mapped[uuid.UUID]
    lesson_id: Mapped[uuid.UUID]  # The lesson may have been removed from the timetable since.
    teacher_id: Mapped[uuid.UUID]
    classroom_id: Mapped[uuid.UUID]
    subject: Mapped[str] = mapped_column(String(200))
    start_datetime: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    end_datetime: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(7))
    note: Mapped[str | None] = mapped_column(String(500))

    __table_args__ = (
        ForeignKeyConstraint(["tenant_id", "student_id"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["tenant_id", "teacher_id"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["tenant_id", "classroom_id"], ["classrooms.tenant_id", "classrooms.id"], ondelete="RESTRICT"),
        UniqueConstraint("tenant_id", "lesson_id", "start_datetime", "student_id", name="uq_lesson_mark"),
        CheckConstraint("status IN ('present', 'late', 'absent', 'excused')", name="ck_lesson_mark_status"),
        Index("ix_lesson_marks_tenant_start", "tenant_id", "start_datetime"),
        Index("ix_lesson_marks_tenant_student", "tenant_id", "student_id", "start_datetime"),
    )


class AttendanceCorrection(TenantIsolatedMixin, Base):
    """A saved mark that was changed. Only added, never rewritten."""
    __tablename__ = "attendance_corrections"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    student_id: Mapped[uuid.UUID]
    kind: Mapped[str] = mapped_column(String(6))
    event_id: Mapped[uuid.UUID]
    subject: Mapped[str] = mapped_column(String(200))
    start_datetime: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    old_status: Mapped[str] = mapped_column(String(7))
    new_status: Mapped[str] = mapped_column(String(7))
    reason: Mapped[str | None] = mapped_column(String(300))
    actor_id: Mapped[uuid.UUID]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.clock_timestamp())

    __table_args__ = (
        ForeignKeyConstraint(["tenant_id", "student_id"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["tenant_id", "actor_id"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"),
        CheckConstraint("kind IN ('lesson', 'study')", name="ck_correction_kind"),
        Index("ix_corrections_event", "tenant_id", "event_id", "student_id", "created_at"),
        Index("ix_corrections_student", "tenant_id", "student_id"),
    )
