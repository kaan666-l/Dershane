from datetime import date, datetime
from typing import Literal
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
    topic: str = Field(min_length=1, max_length=200)
    correct: int = Field(ge=0, le=500)
    wrong: int = Field(ge=0, le=500)
    blank: int = Field(ge=0, le=500)


class ExamHeader(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    exam_date: date
    title: str = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def validate_date(self):
        if self.exam_date > datetime.now(APP_TZ).date():
            raise ValueError("Sınav tarihi gelecekte olamaz.")
        return self


class ExamData(ExamHeader):
    topics: list[Topic] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def validate_result(self):
        if len({t.topic.casefold() for t in self.topics}) != len(self.topics):
            raise ValueError("Bir konu iki kez yazılamaz.")
        if any(t.correct + t.wrong + t.blank == 0 for t in self.topics):
            raise ValueError("Her konu en az bir soru içermeli.")
        return self


class ExamInput(ExamData):
    student_id: UUID


class PersonalExamInput(ExamData):
    """The owner always comes from the session. An unknown field such as student_id is refused."""
    model_config = ConfigDict(extra="forbid")


class BulkChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: int = Field(ge=0)
    student_id: UUID | None  # None: bu sonuç kaydedilmeyecek.


class BulkSave(ExamHeader):
    model_config = ConfigDict(extra="forbid")
    digest: str
    numbers: bool = True
    corrects: UUID | None = None  # The upload that this file is saved instead of.
    choices: list[BulkChoice] = Field(min_length=1, max_length=300)


class BulkCandidate(BaseModel):
    id: UUID
    name: str
    class_branch: str | None
    number: str | None


class BulkEntry(BaseModel):
    key: int
    name: str
    number: str | None
    where: str
    status: Literal["matched", "conflict", "ambiguous", "missing"]  # conflict: numara ve ad aynı kişiyi göstermiyor.
    candidates: list[BulkCandidate]
    topics: list[Topic]


class NetCheck(BaseModel):
    """Nets written in the file against the ones that are worked out from right and wrong answers."""
    checked: int
    differences: list[str]
    divisor: int | None  # When all of them fit another rule than the institution's.


class BulkPreview(BaseModel):
    title: str | None
    exam_date: date | None
    divisor: int
    digest: str
    entries: list[BulkEntry]
    indistinct: list[UUID]  # Adı, sınıfı ve numarası başka bir öğrenciyle aynı olanlar. Sonuç bağlanamaz.
    layout: str | None  # Belgenin okunduğu kayıtlı düzen.
    empty: list[str]  # Hiçbir dersi olmayan satırlar.
    numbers: bool
    nets: NetCheck


class BulkResult(BaseModel):
    created: int
    skipped: int


class ExamPreview(BaseModel):
    student_name: str | None
    name_checked: bool
    title: str | None
    exam_date: date | None
    topics: list[Topic]
    skipped_tables: int
    divisor: int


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