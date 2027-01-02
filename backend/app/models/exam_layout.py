import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKeyConstraint, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TenantIsolatedMixin


class ExamLayout(TenantIsolatedMixin, Base):
    """What each column of a result list means. Found again by its column titles."""
    __tablename__ = "exam_layouts"
    __table_args__ = (
        UniqueConstraint("tenant_id", "header", name="uq_exam_layouts_header"),
        ForeignKeyConstraint(["tenant_id", "actor_id"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"),
    )
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(60))
    header: Mapped[str] = mapped_column(String(64))  # Digest of the titles. The titles themselves are not needed.
    plan: Mapped[dict] = mapped_column(JSONB)
    actor_id: Mapped[uuid.UUID]
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.clock_timestamp())
