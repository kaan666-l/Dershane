from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, LargeBinary
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base


class RequestCounter(Base):
    """One open time window of one limit. Belongs to no institution: requests are counted before sign-in."""
    __tablename__ = "request_counters"

    id: Mapped[bytes] = mapped_column(LargeBinary, primary_key=True)
    hits: Mapped[int]
    expires: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)

    __table_args__ = (CheckConstraint("octet_length(id) = 32", name="ck_request_counter_digest"), {"prefixes": ["UNLOGGED"]})
