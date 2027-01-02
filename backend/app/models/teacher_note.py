"""Teacher notes that reach parents only after the manager approves them."""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import CheckConstraint, DateTime, ForeignKeyConstraint, Index, Integer, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB, UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TenantIsolatedMixin

PENDING, APPROVED, REVISION = "pending", "approved", "revision"


class TeacherNote(TenantIsolatedMixin, Base):
    __tablename__ = "teacher_notes"

    id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    teacher_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True))
    student_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True))
    class_name: Mapped[Optional[str]] = mapped_column(String(100))
    tags: Mapped[list] = mapped_column(JSONB)
    body: Mapped[str] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(8), default=PENDING, server_default=PENDING)
    # Her metin değişikliğinde artar. Müdür yalnız ekranda gördüğü metni onaylayabilir.
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    reason: Mapped[Optional[str]] = mapped_column(String(500))
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.clock_timestamp())
    decided_by: Mapped[Optional[uuid.UUID]] = mapped_column(PGUUID(as_uuid=True))
    decided_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        ForeignKeyConstraint(["tenant_id", "teacher_id"], ["users.tenant_id", "users.id"]),
        ForeignKeyConstraint(["tenant_id", "student_id"], ["users.tenant_id", "users.id"]),
        ForeignKeyConstraint(["tenant_id", "decided_by"], ["users.tenant_id", "users.id"]),
        UniqueConstraint("tenant_id", "id", name="uq_teacher_notes_tenant_id_id"),
        CheckConstraint("char_length(btrim(body)) BETWEEN 1 AND 500", name="ck_teacher_notes_body"),
        CheckConstraint("status IN ('pending', 'approved', 'revision')", name="ck_teacher_notes_status"),
        CheckConstraint("status = 'pending' OR (decided_by IS NOT NULL AND decided_at IS NOT NULL)",
                        name="ck_teacher_notes_decision"),
        CheckConstraint("status <> 'revision' OR reason IS NOT NULL", name="ck_teacher_notes_reason"),
        Index("ix_teacher_notes_queue", "tenant_id", "status", "submitted_at"),
    )


class TeacherNoteRecipient(TenantIsolatedMixin, Base):
    """Parents linked at the moment of approval. No row exists before that."""
    __tablename__ = "teacher_note_recipients"

    tenant_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    note_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    parent_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    read_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    thanked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    study_session_id: Mapped[Optional[uuid.UUID]] = mapped_column(PGUUID(as_uuid=True))

    __table_args__ = (
        ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        ForeignKeyConstraint(["tenant_id", "note_id"], ["teacher_notes.tenant_id", "teacher_notes.id"], ondelete="CASCADE"),
        ForeignKeyConstraint(["tenant_id", "parent_id"], ["users.tenant_id", "users.id"]),
        ForeignKeyConstraint(["tenant_id", "study_session_id"], ["study_sessions.tenant_id", "study_sessions.id"]),
    )
