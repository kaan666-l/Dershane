from __future__ import annotations
import uuid
import enum
from sqlalchemy import (
    BigInteger, CheckConstraint, Column, Date, DateTime, Enum as SQLEnum, ForeignKey, ForeignKeyConstraint, Identity, Integer, Numeric,
    String, UniqueConstraint, func,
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


class Payment(Base, TenantIsolatedMixin):
    """One collected amount, or the same amount below zero when it is taken back. Never changed, see cash.py."""
    __tablename__ = "payments"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_payments_tenant_id_id"),
        UniqueConstraint("tenant_id", "position", name="uq_payments_position"),
        UniqueConstraint("tenant_id", "reverses_id", name="uq_payments_reversed_once"),
        UniqueConstraint("tenant_id", "request_id", name="uq_payments_request"),
        ForeignKeyConstraint(["tenant_id", "installment_id"], ["installments.tenant_id", "installments.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["tenant_id", "actor_id"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"),
        ForeignKeyConstraint(["tenant_id", "reverses_id"], ["payments.tenant_id", "payments.id"]),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    position = Column(BigInteger, Identity(always=True), nullable=False)  # Order of entry. A count covers the entries up to one.
    installment_id = Column(UUID(as_uuid=True), nullable=False)
    amount = Column(Numeric(10, 2), nullable=False)
    method = Column(String(15))  # Empty only for payments older than this list.
    reference = Column(String(255))
    paid_on = Column(Date, nullable=False)
    reason = Column(String(300))
    reverses_id = Column(UUID(as_uuid=True))
    request_id = Column(UUID(as_uuid=True))  # The same request sent twice is carried out once.
    actor_id = Column(UUID(as_uuid=True))
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.clock_timestamp())


class CashCount(Base, TenantIsolatedMixin):
    """The money in the box, counted by a person and compared with the payments since the count before."""
    __tablename__ = "cash_counts"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_cash_count_number"),
        ForeignKeyConstraint(["tenant_id", "actor_id"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    number = Column(Integer, nullable=False)
    through = Column(BigInteger, nullable=False)
    opening = Column(Numeric(12, 2), nullable=False)
    cash_in = Column(Numeric(12, 2), nullable=False)
    cash_out = Column(Numeric(12, 2), nullable=False)
    counted = Column(Numeric(12, 2), nullable=False)
    handed_over = Column(Numeric(12, 2), nullable=False)
    transfers = Column(Numeric(12, 2), nullable=False)
    notes = Column(Numeric(12, 2), nullable=False)
    explanation = Column(String(500))
    actor_id = Column(UUID(as_uuid=True), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.clock_timestamp())

    @property
    def expected(self):
        return self.opening + self.cash_in - self.cash_out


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