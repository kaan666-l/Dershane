from pydantic import BaseModel, ConfigDict
from uuid import UUID
from backend.app.guidance.models import RiskLevel

class RiskLogResponse(BaseModel):
    id: UUID
    student_id: UUID
    risk_level: RiskLevel
    reason: str
    is_resolved: bool

    model_config = ConfigDict(from_attributes=True)