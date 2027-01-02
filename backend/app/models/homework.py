"""
Ödev ve Performans Takibi Modülü — Modeller (`app/models/homework.py`)
===================================================================
Öğretmenlerin ödev atamasını, öğrenciler için durum takibini (exception-based)
ve velilerin takip edebilmesini sağlar.
"""

from __future__ import annotations

import enum
import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import (
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
)
from sqlalchemy import Enum as SAEnum
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TenantIsolatedMixin, TimestampMixin


class HomeworkStatus(str, enum.Enum):
    PENDING = "PENDING"       # Henüz süre geçmedi / Bekliyor
    COMPLETED = "COMPLETED"   # Yapıldı / Teslim edildi
    MISSING = "MISSING"       # Yapılmadı / Süresi geçti (Veliye bildirim tetikler)


class HomeworkFile:
    file_id: Mapped[Optional[uuid.UUID]] = mapped_column(PGUUID(as_uuid=True))
    file_name: Mapped[Optional[str]] = mapped_column(String(160))
    file_size: Mapped[Optional[int]]
    file_scanned_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))

    @property
    def attachment(self):
        if self.file_id:
            return {"name": self.file_name, "size": self.file_size}
        return None


class Homework(HomeworkFile, TimestampMixin, TenantIsolatedMixin, Base):
    """Öğretmen tarafından verilen ödevin temel bilgileri."""

    __tablename__ = "homeworks"

    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    teacher_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)  # Örn: "Matematik kitabı 80-90 arası"
    due_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "teacher_id"],
            ["users.tenant_id", "users.id"],
            ondelete="CASCADE",
            name="fk_homeworks_teacher_same_tenant",
        ),
        Index("ix_homeworks_tenant_teacher", "tenant_id", "teacher_id"),
        Index("ix_homeworks_tenant_due_date", "tenant_id", "due_date"),
    )


class HomeworkSubmission(HomeworkFile, TimestampMixin, TenantIsolatedMixin, Base):
    """Öğrencinin ödev durum takibi (Exception-based kayıt tutulur)."""

    __tablename__ = "homework_submissions"

    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    homework_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("homeworks.id", ondelete="CASCADE"), nullable=False
    )
    student_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    
    submitted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    status: Mapped[HomeworkStatus] = mapped_column(
        SAEnum(HomeworkStatus, name="homework_status"),
        nullable=False,
        default=HomeworkStatus.PENDING,
        server_default=HomeworkStatus.PENDING.value,
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "student_id"],
            ["users.tenant_id", "users.id"],
            ondelete="CASCADE",
            name="fk_homework_submissions_student_same_tenant",
        ),
        Index(
            "ix_homework_submissions_tenant_homework_student",
            "tenant_id",
            "homework_id",
            "student_id",
            unique=True,
        ),
        Index("ix_homework_submissions_tenant_status", "tenant_id", "status"),
    )