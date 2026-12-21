from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from backend.app.database import get_db_session
from backend.app.dependencies import require_roles
from backend.app.models import UserRole
from backend.app.guidance.models import StudentRiskLog
from backend.app.guidance.schemas import RiskLogResponse

router = APIRouter(prefix="/api/v1/guidance", tags=["Guidance & Risk Analytics"])

@router.get("/risks", response_model=list[RiskLogResponse])
async def list_risky_students(
    db: AsyncSession = Depends(get_db_session),
    current_user = Depends(require_roles([UserRole.MUDUR, UserRole.REHBERLIKCI, UserRole.OGRENCI_KOCU]))
):
    """Kurumdaki risk altındaki (not düşüşü veya devamsızlık sorunu olan) öğrencileri listeler."""
    result = await db.execute(
        select(StudentRiskLog).where(
            StudentRiskLog.tenant_id == current_user.tenant_id,
            StudentRiskLog.is_deleted.is_(False),
            StudentRiskLog.is_resolved.is_(False)
        )
    )
    return result.scalars().all()