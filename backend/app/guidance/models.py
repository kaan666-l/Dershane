import uuid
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

class StudentRiskLog(Base, TenantIsolatedMixin, TimestampMixin):
    __tablename__ = "student_risk_logs"

    __table_args__ = (
        ForeignKeyConstraint(["tenant_id", "student_id"], ["users.tenant_id", "users.id"]),
    )
    id = Column(Uuid, primary_key=True, default=uuid.uuid4)
    student_id = Column(Uuid, nullable=False)
    risk_level = Column(SQLEnum(RiskLevel), default=RiskLevel.LOW, nullable=False)
    reason = Column(Text, nullable=False) # Örn: "Son 3 sınavda %18 başarı düşüşü tespit edildi."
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