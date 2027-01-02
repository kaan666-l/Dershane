"""Kişinin kendi verisiyle ilgili başvurusu. Yanıt süresi başvurunun geldiği günden başlar."""
import uuid

from sqlalchemy import CheckConstraint, Column, Date, DateTime, ForeignKey, ForeignKeyConstraint, Index, String, Uuid, text

from backend.app.database import Base

KINDS = ("access", "correct", "erase", "object")


class DataRequest(Base):
    __tablename__ = "data_requests"
    __table_args__ = (
        CheckConstraint("kind IN ('access', 'correct', 'erase', 'object')", name="ck_data_request_kind"),
        CheckConstraint("state IN ('open', 'answered', 'refused')", name="ck_data_request_state"),
        CheckConstraint("(state = 'open') = (closed_at IS NULL)", name="ck_data_request_closed"),
        CheckConstraint("state <> 'answered' OR verified_at IS NOT NULL", name="ck_data_request_verified"),
        *(ForeignKeyConstraint(["tenant_id", column], ["users.tenant_id", "users.id"])
          for column in ("person_id", "requester_id", "verified_by", "closed_by")),
        Index("uq_data_request_open", "tenant_id", "person_id", "kind", unique=True, postgresql_where=text("state = 'open'")),
    )

    id = Column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id = Column(Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    person_id = Column(Uuid, nullable=False)      # Verisi sorulan kişi.
    requester_id = Column(Uuid)                   # Hesabından başvuran kişi. Kâğıt başvuruda boştur.
    requester_name = Column(String(120))          # Kâğıtla veya e-postayla başvuranın adı.
    kind = Column(String(10), nullable=False)
    detail = Column(String(1000))
    received_on = Column(Date, nullable=False)
    verified_at = Column(DateTime(timezone=True))
    verified_by = Column(Uuid)                    # Hesabından başvuranda boş kalır, kimliği oturumu gösterir.
    verified_how = Column(String(10))
    state = Column(String(10), nullable=False, default="open", server_default="open")
    answer = Column(String(1000))
    closed_at = Column(DateTime(timezone=True))
    closed_by = Column(Uuid)
    created_at = Column(DateTime(timezone=True), server_default=text("clock_timestamp()"), nullable=False)
