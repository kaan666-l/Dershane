import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, Index, String, Text, func, text
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TenantIsolatedMixin


class StudyPlan(TenantIsolatedMixin, Base):
    """Approved work on one topic. Results are never copied here, the change is read from the exams themselves."""
    __tablename__ = "study_plans"
    __table_args__ = (
        CheckConstraint("kind = 'homework' OR (kind = 'study' AND homework_id IS NULL)", name="ck_study_plans_kind"),
        CheckConstraint("outcome IN ('done', 'dropped')", name="ck_study_plans_outcome"),
        CheckConstraint("num_nonnulls(closed_at, closed_by, outcome) IN (0, 3)", name="ck_study_plans_closed"),
        ForeignKeyConstraint(["tenant_id", "student_id"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["tenant_id", "actor_id"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["tenant_id", "closed_by"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"),
        Index("uq_study_plans_open", "tenant_id", "student_id", "topic_key", unique=True, postgresql_where=text("closed_at IS NULL")),
        Index("ix_study_plans_student", "tenant_id", "student_id"),
    )
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    student_id: Mapped[uuid.UUID]
    topic: Mapped[str] = mapped_column(String(200))
    topic_key: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(String(10))
    note: Mapped[str] = mapped_column(String(500), default="", server_default="")
    homework_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("homeworks.id", ondelete="SET NULL"))
    actor_id: Mapped[uuid.UUID]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.clock_timestamp())  # Exams of later days show the change.
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_by: Mapped[uuid.UUID | None]
    outcome: Mapped[str | None] = mapped_column(String(10))
