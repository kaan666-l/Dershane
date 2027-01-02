from ..schemas.institution import Finance
from ..schemas.responses import StatusMessage
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, List, Optional
from uuid import UUID
from backend.app.finance.models import InstallmentStatus, PaymentMethod

class ContractCreate(BaseModel):
    student_id: UUID
    total_amount: Decimal = Field(..., gt=0, description="Toplam sözleşme tutarı")
    installment_count: int = Field(..., ge=1, le=24, description="Taksit sayısı")
    first_due_date: date = Field(..., description="İlk taksitin son ödeme tarihi")

class InstallmentResponse(BaseModel):
    id: UUID
    installment_number: int
    amount: Decimal
    due_date: date
    status: InstallmentStatus
    due_soon: bool = False
    paid_at: Optional[date] = None

    model_config = ConfigDict(from_attributes=True)

class ContractResponse(BaseModel):
    id: UUID
    student_id: UUID
    total_amount: Decimal
    installment_count: int
    installments: List[InstallmentResponse] = []

    model_config = ConfigDict(from_attributes=True)

class PaymentEntry(BaseModel):
    id: UUID
    amount: Decimal  # Below zero when a payment is taken back.
    method: PaymentMethod | None
    reference: str | None
    paid_on: date
    created_at: datetime
    reason: str | None
    reverses_id: UUID | None
    actor: str | None


class ManagerInstallment(InstallmentResponse):
    payments: list[PaymentEntry] = []


class ManagerContract(ContractResponse):
    installments: list[ManagerInstallment] = []
    issuer: Finance


class ManualPaymentRequest(BaseModel):
    payment_method: PaymentMethod  # CASH, BANK_TRANSFER, PROMISSORY_NOTE vb.
    provider_ref: Annotated[str, StringConstraints(strip_whitespace=True, max_length=255)] | None = None  # Dekont veya makbuz no
    request_id: UUID | None = None  # Yanıtı alınamayan istek aynı numarayla yinelenir, ikinci kayıt oluşmaz.


class PaymentRecorded(StatusMessage):
    installment_id: UUID


class TakeBack(BaseModel):
    payment_id: UUID
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=300)]


class CashEntry(PaymentEntry):
    installment_number: int
    student: str


class CashStanding(BaseModel):
    opening: Decimal
    cash_in: Decimal
    cash_out: Decimal
    expected: Decimal
    transfers: Decimal
    notes: Decimal


class CashCountView(CashStanding):
    number: int
    created_at: datetime
    counted: Decimal
    handed_over: Decimal
    left: Decimal
    difference: Decimal
    explanation: str | None
    actor: str


class CashDay(BaseModel):
    """Both are empty until the money in the box is counted for the first time."""
    last: CashCountView | None = None
    standing: CashStanding | None = None
    entries: list[CashEntry] = []


Money = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=2)]


class CashClose(BaseModel):
    previous: int = Field(ge=0)  # Number of the last count on the screen, 0 before the first one.
    expected: Decimal | None = Field(None, max_digits=14, decimal_places=2)
    counted: Money
    handed_over: Money = Decimal(0)
    explanation: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] | None = None
