"""
Derslik Modeli (`app/models/classroom.py`)
================================================================
Kurum içerisindeki fiziksel derslikleri ve kapasitelerini temsil eder.
"""

import uuid
from sqlalchemy import String, Integer, UniqueConstraint, Index
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TenantIsolatedMixin, TimestampMixin


class Classroom(TimestampMixin, TenantIsolatedMixin, Base):
    __tablename__ = "classrooms"

    id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(100), nullable=False)  # Örn: "101 Nolu Sınıf"
    grade_level: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    capacity: Mapped[int] = mapped_column(Integer, nullable=False, default=20)  # Kişi kapasitesi

    __table_args__ = (
        UniqueConstraint("tenant_id", "name", name="uq_tenant_classroom_name"),
        Index("ix_classrooms_tenant", "tenant_id"),
        {"extend_existing": True},
    )