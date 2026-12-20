"""
Sınıf ve Akademik Yapı Modelleri
"""

import uuid
from sqlalchemy import ForeignKey, ForeignKeyConstraint, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TenantIsolatedMixin, TimestampMixin


class Classroom(TimestampMixin, TenantIsolatedMixin, Base):
    __tablename__ = "classrooms"
    __table_args__ = {'extend_existing': True}

    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)  # Örn: 12-A
    grade_level: Mapped[int] = mapped_column(nullable=False)         # Örn: 12

    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_classrooms_tenant_id_id"),
        UniqueConstraint("tenant_id", "name", name="uq_classrooms_tenant_name"),
    )