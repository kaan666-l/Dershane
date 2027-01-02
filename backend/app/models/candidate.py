"""A person who asks about a place. Becomes a student by registration, or is erased."""
import uuid

from sqlalchemy import Boolean, Column, Date, DateTime, ForeignKeyConstraint, Integer, Numeric, String, UniqueConstraint, Uuid, func

from .base import Base, TenantIsolatedMixin


class Candidate(Base, TenantIsolatedMixin):
    __tablename__ = "candidates"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_candidates_tenant_id_id"),
        ForeignKeyConstraint(["tenant_id", "student_id"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["tenant_id", "created_by"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"),
    )

    id = Column(Uuid, primary_key=True, default=uuid.uuid4)
    first_name = Column(String(100), nullable=False)
    last_name = Column(String(100), nullable=False)
    level = Column(String(20))
    school = Column(String(120))
    contact_first = Column(String(100))  # The parent or the other adult who is called.
    contact_last = Column(String(100))
    relation = Column(String(10))
    phone = Column(String(25))
    email = Column(String(255))
    source = Column(String(10), nullable=False)
    state = Column(String(11), nullable=False, default="new")
    next_kind = Column(String(11))
    next_at = Column(DateTime(timezone=True))
    offer_amount = Column(Numeric(10, 2))
    offer_count = Column(Integer)
    offer_until = Column(Date)
    allow_call = Column(Boolean, nullable=False, default=False)  # May be contacted about offers, not about the lessons of a student.
    allow_message = Column(Boolean, nullable=False, default=False)
    allow_email = Column(Boolean, nullable=False, default=False)
    allowed_how = Column(String(8))
    allowed_at = Column(DateTime(timezone=True))
    student_id = Column(Uuid)
    created_by = Column(Uuid, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.clock_timestamp())
    closed_at = Column(DateTime(timezone=True))


class CandidateEvent(Base, TenantIsolatedMixin):
    """One talk or decision. Never changed."""
    __tablename__ = "candidate_events"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id", "candidate_id"], ["candidates.tenant_id", "candidates.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["tenant_id", "actor_id"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"),
    )

    id = Column(Uuid, primary_key=True, default=uuid.uuid4)
    candidate_id = Column(Uuid, nullable=False)
    kind = Column(String(11), nullable=False)
    text = Column(String(1000), nullable=False)
    actor_id = Column(Uuid, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.clock_timestamp())
