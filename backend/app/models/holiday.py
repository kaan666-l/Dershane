"""
Tatil ve Öğretmen İzin Modelleri (`app/models/holiday.py`)
================================================================
- TenantHoliday: Kurum genelindeki kapalı günleri/tatilleri tutar.
- TeacherLeave: Öğretmen bazlı özel izinleri/raporları/tatilleri tutar.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import Base, TenantIsolatedMixin, TimestampMixin


class TenantHoliday(TimestampMixin, TenantIsolatedMixin, Base):
    """Kurumun genel tatil günleri (Resmi tatiller, aralar vb.)."""
    __tablename__ = "tenant_holidays"

    id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    
    name: Mapped[str] = mapped_column(String(150), nullable=False)  # Örn: "29 Ekim Cumhuriyet Bayramı"
    start_datetime: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_datetime: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    tenant: Mapped["Tenant"] = relationship("Tenant", foreign_keys=[tenant_id])

    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_tenant_holidays_tenant_id_id"),
        Index("ix_tenant_holidays_dates", "tenant_id", "start_datetime", "end_datetime"),
    )


class TeacherLeave(TimestampMixin, TenantIsolatedMixin, Base):
    """Öğretmenlerin bireysel izin, rapor veya mazeret saatleri."""
    __tablename__ = "teacher_leaves"

    id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    teacher_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)

    reason: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)  # Örn: "Yıllık İzin" veya "Doktor Raporu"
    start_datetime: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_datetime: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "teacher_id"],
            ["users.tenant_id", "users.id"],
            ondelete="CASCADE",
            name="fk_teacher_leaves_teacher_same_tenant",
        ),
        UniqueConstraint("tenant_id", "id", name="uq_teacher_leaves_tenant_id_id"),
        Index("ix_teacher_leaves_teacher_dates", "tenant_id", "teacher_id", "start_datetime", "end_datetime"),
    )