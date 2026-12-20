from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload
from uuid import UUID

from backend.app.database import get_db_session
from backend.app.dependencies import get_current_user
from backend.app.finance.models import Contract
from backend.app.finance.schemas import ContractResponse

router = APIRouter(prefix="/api/v1/portal", tags=["Student & Parent Portal"])

@router.get("/my-contracts", response_model=list[ContractResponse])
async def get_my_contracts(
    db: AsyncSession = Depends(get_db_session),
    current_user = Depends(get_current_user)
):
    """Öğrencinin veya velinin kendi sözleşmelerini ve taksit durumlarını listeler."""
    try:
        # Eğer giriş yapan kullanıcı öğrenci ise doğrudan kendi ID'si
        # Veli ise velisi olduğu öğrencinin ID'si üzerinden sorgu atılır
        student_id = getattr(current_user, "student_id", current_user.id) # Varsayım olarak öğrencinin kendisi
        
        result = await db.execute(
            select(Contract)
            .options(selectinload(Contract.installments))
            .where(Contract.student_id == student_id)
        )
        contracts = result.scalars().all()
        return contracts
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))