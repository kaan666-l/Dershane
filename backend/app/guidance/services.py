from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from .models import PracticeExam, RiskLevel, StudentRiskLog


class GuidanceService:
    @staticmethod
    async def analyze_student_performance(db: AsyncSession, tenant_id, student_id,
                                          recent: list[PracticeExam]) -> None:
        """Compare the latest normalized net with the two preceding results."""
        if len(recent) < 3:
            return
        latest, second, third = recent
        previous = (second.percent + third.percent) / 2
        if previous <= 0:
            return
        drop = 100 * (previous - latest.percent) / previous
        if drop < 15 or await db.scalar(select(StudentRiskLog.id).where(
            StudentRiskLog.tenant_id == tenant_id, StudentRiskLog.student_id == student_id,
            StudentRiskLog.exam_id == latest.id,
        )):
            return
        db.add(StudentRiskLog(
            tenant_id=tenant_id, student_id=student_id, exam_id=latest.id,
            risk_level=RiskLevel.HIGH if drop < 25 else RiskLevel.CRITICAL,
            reason=f"{latest.title} · Net oranı önceki iki sınavın ortalamasına göre %{drop:.1f} düştü "
                   f"(%{previous:.1f} → %{latest.percent:.1f}).",
        ))