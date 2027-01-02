"""A call to the parents that somebody has to make."""
import uuid
from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKeyConstraint, Index, String, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TenantIsolatedMixin


class CallTask(TenantIsolatedMixin, Base):
    """One open task per student. `events` are the absences it is about, as they were when it was closed."""
    __tablename__ = "call_tasks"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_call_tasks_tenant_id_id"),
        ForeignKeyConstraint(["tenant_id", "student_id"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["tenant_id", "assignee_id"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"),
        Index("uq_call_tasks_one", "tenant_id", "student_id", "kind", unique=True, postgresql_where=text("state <> 'done'")),
        Index("ix_call_tasks_state", "tenant_id", "state", "due_on"),
    )
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    student_id: Mapped[uuid.UUID]
    kind: Mapped[str] = mapped_column(String(8), default="absence")
    events: Mapped[list] = mapped_column(JSONB)
    state: Mapped[str] = mapped_column(String(9), default="open")  # withdrawn: a corrected mark left nothing to call about.
    due_on: Mapped[date] = mapped_column(Date)
    assignee_id: Mapped[uuid.UUID | None]
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CallNote(TenantIsolatedMixin, Base):
    """What came out of one call. Never changed."""
    __tablename__ = "call_notes"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id", "task_id"], ["call_tasks.tenant_id", "call_tasks.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["tenant_id", "actor_id"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"),
        Index("ix_call_notes_task", "tenant_id", "task_id", "created_at"),
    )
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    task_id: Mapped[uuid.UUID]
    actor_id: Mapped[uuid.UUID]
    result: Mapped[str] = mapped_column(String(7))
    text: Mapped[str | None] = mapped_column(String(900))
    next_on: Mapped[date | None] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.clock_timestamp())
