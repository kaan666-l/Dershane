from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload
from uuid import UUID

from backend.app.database import get_db_session
from backend.app.dependencies import require_roles
from backend.app.models import User, UserRole
from backend.app.routers.parent import require_child
from backend.app.finance.models import Contract, Installment
from backend.app.finance.schemas import ContractResponse
from backend.app.schemas.responses import errors

router = APIRouter(prefix="/api/v1/portal", tags=["Student & Parent Portal"], responses=errors(401, 403))

@router.get("/my-contracts", response_model=list[ContractResponse], responses=errors(422))
async def get_my_contracts(
    student_id: UUID | None = None,
    db: AsyncSession = Depends(get_db_session),
    current_user: User = Depends(require_roles([UserRole.OGRENCI, UserRole.VELI])),
):
    if current_user.role == UserRole.VELI:
        if not student_id:
            raise HTTPException(422, "Öğrenci seçin.")
        await require_child(db, current_user, student_id)
    elif student_id and student_id != current_user.id:
        raise HTTPException(403, "Yalnızca kendi sözleşmelerinizi görebilirsiniz.")
    query = select(Contract).where(
        Contract.tenant_id == current_user.tenant_id, Contract.student_id == (student_id or current_user.id),
        Contract.is_deleted.is_(False),
    ).options(selectinload(Contract.installments.and_(
        Installment.tenant_id == current_user.tenant_id, Installment.is_deleted.is_(False),
    )))
    return (await db.scalars(query)).all()
