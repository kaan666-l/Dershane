from decimal import Decimal
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from backend.app.models.etut import StudySession, StudySessionStatus

class PayrollService:
    @staticmethod
    async def calculate_teacher_payroll(
        db: AsyncSession, 
        tenant_id: str, 
        teacher_id: str, 
        hourly_rate: Decimal
    ) -> dict:
        """
        Öğretmenin tamamlanan etüt/ders saatlerini hesaplar ve toplam hak edişini döner.
        """
        result = await db.execute(
            select(StudySession).where(
                StudySession.tenant_id == tenant_id,
                StudySession.teacher_id == teacher_id,
                StudySession.is_coaching.is_(False),
                StudySession.status == StudySessionStatus.COMPLETED
            )
        )
        completed_sessions = result.scalars().all()
        
        # Her etübün 1 saat olduğunu varsayarsak veya süre bazlı:
        total_hours = len(completed_sessions)
        total_payout = Decimal(total_hours) * hourly_rate

        return {
            "teacher_id": teacher_id,
            "completed_lessons_count": total_hours,
            "hourly_rate": float(hourly_rate),
            "total_payout": float(total_payout)
        }