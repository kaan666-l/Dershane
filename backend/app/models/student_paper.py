"""A paper that a student handed in or does not need. A paper without a row is still missing."""
import uuid

from sqlalchemy import Column, DateTime, ForeignKeyConstraint, String, UniqueConstraint, Uuid

from .base import Base, TenantIsolatedMixin
from .homework import HomeworkFile


class StudentPaper(HomeworkFile, TenantIsolatedMixin, Base):
    __tablename__ = "student_papers"
    __table_args__ = (
        UniqueConstraint("tenant_id", "student_id", "kind", "term", name="uq_student_papers"),
        ForeignKeyConstraint(["tenant_id", "student_id"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["tenant_id", "actor_id"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"),
    )

    id = Column(Uuid, primary_key=True, default=uuid.uuid4)
    student_id = Column(Uuid, nullable=False)
    kind = Column(String(8), nullable=False)     # The key of the kind in the settings of the institution.
    title = Column(String(100), nullable=False)  # Its name on that day. It stays when the kind is removed.
    term = Column(String(20), nullable=False)    # Empty for a paper that is asked for once.
    state = Column(String(8), nullable=False)
    actor_id = Column(Uuid, nullable=False)
    decided_at = Column(DateTime(timezone=True), nullable=False)
