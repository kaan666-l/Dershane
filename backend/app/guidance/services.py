from collections import defaultdict

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from ..models import Tenant, User, UserRole
from ..services.notification_service import notify
from ..schemas.institution import Rules
from .models import PracticeExam, RiskLevel, StudentRiskLog

NEWEST_FIRST = (PracticeExam.exam_date.desc(), PracticeExam.created_at.desc())


class GuidanceService:
    @staticmethod
    async def recent_exams(db: AsyncSession, tenant_id, student_ids) -> dict:
        """The three latest results of each student, newest first, in one query."""
        ranked = select(PracticeExam.id, func.row_number().over(
            partition_by=PracticeExam.student_id, order_by=NEWEST_FIRST).label("place"),
        ).where(PracticeExam.tenant_id == tenant_id, PracticeExam.student_id.in_(student_ids)).subquery()
        result = defaultdict(list)
        for exam in await db.scalars(select(PracticeExam).join(ranked, ranked.c.id == PracticeExam.id).where(
                PracticeExam.tenant_id == tenant_id, ranked.c.place <= 3).order_by(*NEWEST_FIRST)):
            result[exam.student_id].append(exam)
        return result

    @staticmethod
    def performance_drop(recent: list[PracticeExam]):
        """Compare the latest normalized net with the two preceding results. Returns (previous, drop) or None."""
        if len(recent) < 3:
            return None
        latest, second, third = recent
        previous = (second.percent + third.percent) / 2
        if previous <= 0:
            return None
        return previous, 100 * (previous - latest.percent) / previous

    @staticmethod
    async def analyze_students(db: AsyncSession, tenant_id, student_ids, rules: Rules) -> None:
        """Risk rules for one or many students. The number of reads does not grow with the students."""
        student_ids = list(student_ids)
        histories = await GuidanceService.recent_exams(db, tenant_id, student_ids)
        risks = []
        for student in student_ids:
            result = GuidanceService.performance_drop(histories[student])
            if result and result[1] >= rules.high:
                risks.append((histories[student][0], *result))
        if not risks:
            return
        logged = set(await db.scalars(select(StudentRiskLog.exam_id).where(
            StudentRiskLog.tenant_id == tenant_id, StudentRiskLog.exam_id.in_([latest.id for latest, *_ in risks]))))
        risks = [risk for risk in risks if risk[0].id not in logged]
        if not risks:
            return
        recipients = (await db.scalars(select(User.id).where(
            User.tenant_id == tenant_id, User.is_deleted.is_(False), User.is_active.is_(True),
            User.role.in_([UserRole.REHBERLIKCI, UserRole.OGRENCI_KOCU])))).all()
        # The session keeps only weak references. Holding the tenant here lets every notify() below
        # find it, with its event preferences, in the identity map instead of reading it again.
        tenant = await db.get(Tenant, tenant_id)
        for latest, previous, drop in risks:
            db.add(StudentRiskLog(
                tenant_id=tenant_id, student_id=latest.student_id, exam_id=latest.id,
                risk_level=RiskLevel.HIGH if drop < rules.critical else RiskLevel.CRITICAL,
                reason=f"{latest.title} · Net oranı önceki iki sınavın ortalamasına göre %{drop:.1f} düştü "
                       f"(%{previous:.1f} → %{latest.percent:.1f}).",
            ))
            await notify(db, tenant.id, "risk",recipients, "Başarı düşüşü uyarısı",
                         f"{latest.title} için rehberlik ekranında yeni bir kayıt var.", reference=latest.id)
