from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from backend.app.guidance.models import StudentRiskLog, RiskLevel

class GuidanceService:
    @staticmethod
    async def analyze_student_performance(db: AsyncSession, tenant_id: str, student_id: str, recent_grades: list[float]) -> StudentRiskLog | None:
        """
        Öğrencinin son sınav notlarını inceler. 
        Eğer son 3 sınav ortalaması önceki döneme göre %15 veya daha fazla düştüyse risk logu üretir.
        """
        if len(recent_grades) < 3:
            return None # Analiz için yeterli veri yok

        # Basit bir %15 düşüş simülasyonu / hesaplaması
        previous_avg = sum(recent_grades[:-1]) / len(recent_grades[:-1])
        latest_grade = recent_grades[-1]

        drop_percentage = ((previous_avg - latest_grade) / previous_avg) * 100 if previous_avg > 0 else 0

        if drop_percentage >= 15.0:
            risk_log = StudentRiskLog(
                tenant_id=tenant_id,
                student_id=student_id,
                risk_level=RiskLevel.HIGH if drop_percentage < 25 else RiskLevel.CRITICAL,
                reason=f"Akademik başarıda %{drop_percentage:.1f} oranında ani düşüş tespit edildi (Son not: {latest_grade}, Önceki ortalama: {previous_avg:.1f})."
            )
            db.add(risk_log)
            await db.commit()
            await db.refresh(risk_log)
            return risk_log

        return None