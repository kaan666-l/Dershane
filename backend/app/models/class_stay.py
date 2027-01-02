"""A class that a student was in until `ended_at`. The present class is in the profile."""
import uuid

from sqlalchemy import Column, DateTime, ForeignKeyConstraint, String, Uuid

from .base import Base, TenantIsolatedMixin


class ClassStay(Base, TenantIsolatedMixin):
    __tablename__ = "class_stays"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id", "student_id"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["tenant_id", "actor_id"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"),
    )

    id = Column(Uuid, primary_key=True, default=uuid.uuid4)
    student_id = Column(Uuid, nullable=False)
    classroom_id = Column(Uuid)  # Not a foreign key: the name below stays when the class is removed.
    class_name = Column(String(100))
    started_at = Column(DateTime(timezone=True), nullable=False)
    ended_at = Column(DateTime(timezone=True), nullable=False)
    outcome = Column(String(9), nullable=False)
    actor_id = Column(Uuid, nullable=False)
