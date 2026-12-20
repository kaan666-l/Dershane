from datetime import date, timedelta
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from decimal import Decimal
from uuid import UUID
from backend.app.finance.models import Contract, Installment, InstallmentStatus, PaymentMethod

class FinanceService:
    @staticmethod
    async def create_contract_with_installments(
        db: AsyncSession, 
        tenant_id: str, 
        student_id: str, 
        total_amount: Decimal, 
        installment_count: int,
        first_due_date: date
    ) -> Contract:
        # 1. Sözleşmeyi oluştur
        contract = Contract(
            tenant_id=tenant_id,
            student_id=student_id,
            total_amount=total_amount,
            installment_count=installment_count
        )
        db.add(contract)
        await db.flush() # contract.id almak için flush ediyoruz

        # 2. Taksit tutarlarını hesapla (kuruş farkları son taksite eklenebilir)
        base_installment_amount = (total_amount / installment_count).quantize(Decimal("0.01"))
        
        current_due_date = first_due_date
        accumulated_amount = Decimal("0.00")

        for i in range(1, installment_count + 1):
            # Son taksitte küsurat farklarını kapat
            if i == installment_count:
                installment_amount = total_amount - accumulated_amount
            else:
                installment_amount = base_installment_amount
                
            accumulated_amount += installment_amount

            installment = Installment(
                tenant_id=tenant_id,
                contract_id=contract.id,
                installment_number=i,
                amount=installment_amount,
                due_date=current_due_date,
                status=InstallmentStatus.UNPAID
            )
            db.add(installment)

            # Bir sonraki ayın aynı günü için tarih hesaplama
            if current_due_date.month == 12:
                current_due_date = date(current_due_date.year + 1, 1, current_due_date.day)
            else:
                try:
                    current_due_date = date(current_due_date.year, current_due_date.month + 1, current_due_date.day)
                except ValueError:
                    current_due_date = (current_due_date.replace(day=1) + timedelta(days=32)).replace(day=1) - timedelta(days=1)

        await db.commit()
        await db.refresh(contract)
        return contract

    @staticmethod
    async def initiate_payment(db: AsyncSession, installment_id: UUID) -> dict:
        result = await db.execute(select(Installment).where(Installment.id == installment_id))
        installment = result.scalars().first()
        
        if not installment:
            raise ValueError("Taksit bulunamadı.")
        if installment.status == InstallmentStatus.PAID:
            raise ValueError("Bu taksit zaten ödenmiş.")

        mock_token = f"paytr_token_rnd_{str(installment.id)[:8]}"
        
        return {
            "installment_id": installment.id,
            "amount": float(installment.amount),
            "payment_token": mock_token,
            "gateway_url": "https://www.paytr.com/odeme/guvenli/asdasd"
        }

    @staticmethod
    async def mark_installment_as_paid(
        db: AsyncSession, 
        installment_id: UUID, 
        provider_ref: str | None = None,
        payment_method: PaymentMethod = PaymentMethod.CREDIT_CARD,
        approved_by_id: UUID | None = None
    ) -> Installment:
        result = await db.execute(select(Installment).where(Installment.id == installment_id))
        installment = result.scalars().first()
        
        if not installment:
            raise ValueError("Taksit bulunamadı.")

        installment.status = InstallmentStatus.PAID
        installment.paid_at = date.today()
        installment.payment_method = payment_method
        installment.payment_provider_ref = provider_ref
        installment.approved_by_id = approved_by_id
        
        await db.commit()
        await db.refresh(installment)
        return installment