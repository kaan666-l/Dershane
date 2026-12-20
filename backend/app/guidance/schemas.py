from pydantic import BaseModel
from typing import List, Optional
from backend.app.guidance.models import RiskLevel

class RiskLogResponse(BaseModel):
    id: str
    student_id: str
    risk_level: RiskLevel
    reason: str
    is_resolved: bool

    class Config:
        from_attributes = True