from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from backend.app.database import get_db_session
from backend.app.dependencies import get_current_user
from backend.app.guidance.models import StudentRiskLog
from backend.app.guidance.schemas import RiskLogResponse

router = APIRouter(prefix="/api/v1/guidance", tags=["Guidance & Risk Analytics"])

@router.get("/risks", response_model=list[RiskLogResponse])
async def list_risky_students(
    db: AsyncSession = Depends(get_db_session),
    current_user = Depends(get_current_user)
):
    """Kurumdaki risk altındaki (not düşüşü veya devamsızlık sorunu olan) öğrencileri listeler."""
    tenant_id = getattr(current_user, "tenant_id", "default_tenant")
    result = await db.execute(
        select(StudentRiskLog).where(
            StudentRiskLog.tenant_id == tenant_id,
            StudentRiskLog.is_resolved == False
        )
    )
    return result.scalars().all()