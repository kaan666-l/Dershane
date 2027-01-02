from calendar import monthrange
from datetime import date
from sqlalchemy.ext.asyncio import AsyncSession
from decimal import Decimal
from backend.app.finance.models import Contract, Installment, InstallmentStatus

def month_later(day, months):
    """The same day of a later month. The 31st becomes the last day of a shorter month and returns after it."""
    year, month = divmod(day.year * 12 + day.month - 1 + months, 12)
    return date(year, month + 1, min(day.day, monthrange(year, month + 1)[1]))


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
                due_date=month_later(first_due_date, i - 1),
                status=InstallmentStatus.UNPAID
            )
            db.add(installment)

        await db.flush()
        return contract
