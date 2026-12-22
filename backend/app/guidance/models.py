import uuid
from sqlalchemy import Date, DateTime, SmallInteger, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy import Uuid, ForeignKeyConstraint, Column, String, Text, ForeignKey, Float, Boolean, Enum as SQLEnum
from sqlalchemy.orm import relationship
import enum

from backend.app.database import Base
from backend.app.models.base import TenantIsolatedMixin, TimestampMixin

class RiskLevel(str, enum.Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"

class PracticeExam(TenantIsolatedMixin, Base):
    __tablename__ = "practice_exams"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id", "student_id"], ["users.tenant_id", "users.id"]),
    )
    id = Column(Uuid, primary_key=True, default=uuid.uuid4)
    student_id = Column(Uuid, nullable=False)
    title = Column(String(100), nullable=False)
    exam_date = Column(Date, nullable=False)
    divisor = Column(SmallInteger, nullable=False, server_default="4")
    topics = Column(JSONB, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.clock_timestamp())

    @property
    def net(self):
        return sum(t["correct"] - t["wrong"] / self.divisor for t in self.topics)

    @property
    def percent(self):
        total = sum(t["correct"] + t["wrong"] + t["blank"] for t in self.topics)
        return 100 * self.net / total


class StudentRiskLog(Base, TenantIsolatedMixin, TimestampMixin):
    __tablename__ = "student_risk_logs"

    __table_args__ = (
        ForeignKeyConstraint(["tenant_id", "student_id"], ["users.tenant_id", "users.id"]),
    )
    id = Column(Uuid, primary_key=True, default=uuid.uuid4)
    student_id = Column(Uuid, nullable=False)
    risk_level = Column(SQLEnum(RiskLevel), default=RiskLevel.LOW, nullable=False)
    reason = Column(Text, nullable=False) # Örn: "Son 3 sınavda %18 başarı düşüşü tespit edildi."
    exam_id = Column(Uuid, unique=True)
    resolution = Column(String(500))
    resolved_by = Column(Uuid)
    resolved_at = Column(DateTime(timezone=True))
    is_resolved = Column(Boolean, default=False, nullable=False)

    student = relationship("User", foreign_keys=[student_id])

class GuidanceNote(Base, TenantIsolatedMixin, TimestampMixin):
    __tablename__ = "guidance_notes"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    student_id = Column(String(36), ForeignKey("users.id"), nullable=False)
    counselor_id = Column(String(36), ForeignKey("users.id"), nullable=False) # Rehber öğretmen
    note = Column(Text, nullable=False)

    # Doğru ilişkiler (birden fazla FK aynı tabloya baktığı için her ikisini de belirtiyoruz)
    student = relationship("User", foreign_keys=[student_id])
    counselor = relationship("User", foreign_keys=[counselor_id])