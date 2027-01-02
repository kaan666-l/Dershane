"""How one hour of a weekly lesson really takes place. Without a time it does not take place at all."""
import uuid
from datetime import date, datetime

from sqlalchemy import DateTime, ForeignKeyConstraint, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TenantIsolatedMixin


class LessonChange(TenantIsolatedMixin, Base):
    __tablename__ = "lesson_changes"
    __table_args__ = (
        UniqueConstraint("tenant_id", "lesson_id", "day", name="uq_lesson_changes_hour"),
        ForeignKeyConstraint(["tenant_id", "lesson_id"], ["class_schedules.tenant_id", "class_schedules.id"], ondelete="CASCADE"),
        ForeignKeyConstraint(["tenant_id", "teacher_id"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["tenant_id", "actor_id"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    lesson_id: Mapped[uuid.UUID]
    day: Mapped[date]  # The day in the weekly timetable, also when the hour moved to another day.
    teacher_id: Mapped[uuid.UUID | None]
    start_datetime: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    end_datetime: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    actor_id: Mapped[uuid.UUID]
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
