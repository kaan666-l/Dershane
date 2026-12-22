from datetime import date, datetime
from pydantic import BaseModel, ConfigDict, Field, model_validator
from backend.app.core.config import APP_TZ
from uuid import UUID
from backend.app.guidance.models import RiskLevel

class RiskLogResponse(BaseModel):
    id: UUID
    student_id: UUID
    risk_level: RiskLevel
    reason: str
    is_resolved: bool
    resolution: str | None = None
    resolved_at: datetime | None = None
    resolved_by: UUID | None = None

    model_config = ConfigDict(from_attributes=True)


class Resolution(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    note: str = Field(min_length=1, max_length=500)


class Topic(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, strict=True)
    topic: str = Field(min_length=1, max_length=100)
    correct: int = Field(ge=0, le=500)
    wrong: int = Field(ge=0, le=500)
    blank: int = Field(ge=0, le=500)


class ExamInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    student_id: UUID
    exam_date: date
    title: str = Field(min_length=1, max_length=100)
    topics: list[Topic] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def validate_result(self):
        if self.exam_date > datetime.now(APP_TZ).date():
            raise ValueError("Sınav tarihi gelecekte olamaz.")
        if len({t.topic.casefold() for t in self.topics}) != len(self.topics):
            raise ValueError("Bir konu iki kez yazılamaz.")
        if any(t.correct + t.wrong + t.blank == 0 for t in self.topics):
            raise ValueError("Her konu en az bir soru içermeli.")
        return self


class ExamResult(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    student_id: UUID
    exam_date: date
    title: str
    topics: list[Topic]
    divisor: int
    net: float
    percent: float