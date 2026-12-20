"""
Base ve Ortak Mixin Modülleri
"""
from datetime import datetime
from typing import Optional
from sqlalchemy import DateTime, Boolean, func
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.database import Base, TenantIsolatedMixin  # Re-exporting base structures


class TimestampMixin:
    """created_at / updated_at ve Soft Delete (Mantıksal Silme) kolonları.
    Bu mixin'i miras alan tüm tablolar otomatik olarak audit ve soft-delete yeteneği kazanır."""

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
    is_deleted: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    deleted_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )