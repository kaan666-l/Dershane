from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from ..models import User, UserRole
from ..services.notification_service import notify
from ..schemas.institution import Rules
from .models import PracticeExam, RiskLevel, StudentRiskLog


class GuidanceService:
    @staticmethod
    async def analyze_student_performance(db: AsyncSession, tenant_id, student_id,
                                          recent: list[PracticeExam], rules: Rules) -> None:
        """Compare the latest normalized net with the two preceding results."""
        if len(recent) < 3:
            return
        latest, second, third = recent
        previous = (second.percent + third.percent) / 2
        if previous <= 0:
            return
        drop = 100 * (previous - latest.percent) / previous
        if drop < rules.high or await db.scalar(select(StudentRiskLog.id).where(
            StudentRiskLog.tenant_id == tenant_id, StudentRiskLog.student_id == student_id,
            StudentRiskLog.exam_id == latest.id,
        )):
            return
        db.add(StudentRiskLog(
            tenant_id=tenant_id, student_id=student_id, exam_id=latest.id,
            risk_level=RiskLevel.HIGH if drop < rules.critical else RiskLevel.CRITICAL,
            reason=f"{latest.title} · Net oranı önceki iki sınavın ortalamasına göre %{drop:.1f} düştü "
                   f"(%{previous:.1f} → %{latest.percent:.1f}).",
        ))
        recipients = await db.scalars(select(User.id).where(
            User.tenant_id == tenant_id, User.is_deleted.is_(False), User.is_active.is_(True),
            User.role.in_([UserRole.REHBERLIKCI, UserRole.OGRENCI_KOCU])))
        await notify(db, tenant_id, "risk", recipients, "Başarı düşüşü uyarısı",
                     f"{latest.title} için rehberlik ekranında yeni bir kayıt var.", reference=latest.id)
