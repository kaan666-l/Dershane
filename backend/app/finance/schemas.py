from ..schemas.institution import Finance
from ..schemas.responses import StatusMessage
from pydantic import BaseModel, ConfigDict, Field
from datetime import date
from decimal import Decimal
from typing import List, Optional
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

class ManagerContract(ContractResponse):
    issuer: Finance


class ManualPaymentRequest(BaseModel):
    payment_method: PaymentMethod  # CASH, BANK_TRANSFER, PROMISSORY_NOTE vb.
    provider_ref: Optional[str] = Field(None, max_length=255)  # Dekont no veya makbuz no (opsiyonel)


class PaymentRecorded(StatusMessage):
    installment_id: UUID
