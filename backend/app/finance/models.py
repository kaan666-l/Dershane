from __future__ import annotations
import uuid
import enum
from sqlalchemy import (
    CheckConstraint, Column, Date, DateTime, Enum as SQLEnum, ForeignKey, ForeignKeyConstraint, Integer, Numeric, String,
    UniqueConstraint, func,
)
from sqlalchemy.orm import relationship
from sqlalchemy.dialects.postgresql import UUID

from backend.app.database import Base
from backend.app.models.base import TenantIsolatedMixin, TimestampMixin

class PaymentMethod(str, enum.Enum):
    CASH = "CASH"                        # Elden Nakit
    BANK_TRANSFER = "BANK_TRANSFER"      # Havale / EFT
    CREDIT_CARD = "CREDIT_CARD"          # Sanal POS (Iyzico/PayTR)
    PROMISSORY_NOTE = "PROMISSORY_NOTE"  # Senet

class InstallmentStatus(str, enum.Enum):
    UNPAID = "UNPAID"
    PAID = "PAID"
    OVERDUE = "OVERDUE"

class Contract(Base, TenantIsolatedMixin, TimestampMixin):
    __tablename__ = "contracts"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    student_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    total_amount = Column(Numeric(10, 2), nullable=False)
    installment_count = Column(Integer, nullable=False, default=1)
    
    # İlişkiler
    student = relationship("User", foreign_keys=[student_id])
    installments = relationship("Installment", back_populates="contract", cascade="all, delete-orphan",
                                order_by="Installment.installment_number")

class Installment(Base, TenantIsolatedMixin, TimestampMixin):
    __tablename__ = "installments"
    __table_args__ = (UniqueConstraint("tenant_id", "id", name="uq_installments_tenant_id_id"),)

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    contract_id = Column(UUID(as_uuid=True), ForeignKey("contracts.id"), nullable=False)
    installment_number = Column(Integer, nullable=False)
    amount = Column(Numeric(10, 2), nullable=False)
    due_date = Column(Date, nullable=False)
    status = Column(SQLEnum(InstallmentStatus), default=InstallmentStatus.UNPAID, nullable=False)
    payment_method = Column(SQLEnum(PaymentMethod), nullable=True)
    approved_by_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True) # Onaylayan muhasebeci/yönetici
    
    # Ödeme Detayları
    paid_at = Column(Date, nullable=True)
    payment_provider_ref = Column(String(255), nullable=True) # Iyzico/PayTR işlem referansı

    contract = relationship("Contract", back_populates="installments")


class InstallmentReminder(Base, TenantIsolatedMixin):
    """One row per person and stage. The primary key makes a second notification impossible."""
    __tablename__ = "installment_reminders"

    tenant_id = Column(UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True)
    installment_id = Column(UUID(as_uuid=True), primary_key=True)
    user_id = Column(UUID(as_uuid=True), primary_key=True)
    stage = Column(String(8), primary_key=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.clock_timestamp())

    __table_args__ = (
        ForeignKeyConstraint(["tenant_id", "installment_id"], ["installments.tenant_id", "installments.id"], ondelete="CASCADE"),
        ForeignKeyConstraint(["tenant_id", "user_id"], ["users.tenant_id", "users.id"], ondelete="CASCADE"),
        CheckConstraint("stage IN ('upcoming', 'due', 'overdue')", name="ck_installment_reminders_stage"),
    )