"""The next weekly timetable while it is being prepared. It is kept apart from the lessons, so nothing else can show it."""
import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKeyConstraint, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TenantIsolatedMixin


class TimetableDraft(TenantIsolatedMixin, Base):
    __tablename__ = "timetable_drafts"
    __table_args__ = (
        UniqueConstraint("tenant_id", name="uq_timetable_drafts_tenant"),
        ForeignKeyConstraint(["tenant_id", "actor_id"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    lessons: Mapped[list] = mapped_column(JSONB)  # schemas.timetable.DraftLesson
    version: Mapped[int] = mapped_column(default=1)
    actor_id: Mapped[uuid.UUID]
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
