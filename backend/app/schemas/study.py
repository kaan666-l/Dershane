from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.app.models.etut import StudySessionStatus
from .attendance import Mark


class StudySessionCreate(BaseModel):
    """Yeni bir etüt randevusu talebi."""
    

    model_config = ConfigDict(from_attributes=True)

    teacher_id: uuid.UUID
    classroom_id: Optional[uuid.UUID] = None
    subject: str = Field(..., min_length=2, max_length=200)
    notes: Optional[str] = Field(default=None, max_length=500)
    start_datetime: datetime
    end_datetime: datetime | None = None

    @field_validator("start_datetime", "end_datetime")
    @classmethod
    def _require_timezone_aware(cls, v: datetime) -> datetime:
        if v is not None and v.tzinfo is None:
            raise ValueError(
                "Tarih/saat alanı timezone bilgisi içermelidir "
                "(ör. '2026-09-10T09:00:00+03:00')."
            )
        return v

    @model_validator(mode="after")
    def _validate_range(self) -> "StudySessionCreate":
        if self.end_datetime is None:
            return self
        if self.end_datetime <= self.start_datetime:
            raise ValueError("Bitiş zamanı, başlangıç zamanından sonra olmalıdır.")
        
        if self.start_datetime.date() != self.end_datetime.date():
            raise ValueError(
                "Bir etüt seansı gece yarısını geçemez "
                "(başlangıç ve bitiş aynı takvim günü içinde olmalıdır)."
            )
        return self


class StudySessionOut(BaseModel):
    """API'ye dışa açılan etüt seansı temsili."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    teacher_id: uuid.UUID
    student_id: uuid.UUID | None
    subject: str
    notes: Optional[str]
    start_datetime: datetime
    end_datetime: datetime
    status: StudySessionStatus
    created_at: datetime
    updated_at: Optional[datetime]


class AttendanceUpdate(BaseModel):
    """Öğretmenin yoklama alırken göndereceği veri."""
    status: StudySessionStatus = Field(..., description="COMPLETED veya ABSENT olmalıdır.")

    @field_validator("status")
    @classmethod
    def _validate_status(cls, v: StudySessionStatus) -> StudySessionStatus:
        if v not in (StudySessionStatus.COMPLETED, StudySessionStatus.ABSENT):
            raise ValueError("Yoklama durumu sadece COMPLETED (Katıldı) veya ABSENT (Devamsız) olabilir.")
        return v


class AttendanceHistoryItem(BaseModel):
    session_id: uuid.UUID
    subject: str
    start_datetime: datetime
    status: Mark


class AttendanceReportOut(BaseModel):
    """Öğrencinin devamsızlık özet raporu."""
    student_id: uuid.UUID
    total_past_sessions: int
    attended_count: int
    absent_count: int
    attendance_rate_percent: float
    records: list[AttendanceHistoryItem] = Field(default_factory=list)


class StudyAssignment(StudySessionCreate):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    student_id: uuid.UUID | None = None
    student_ids: list[uuid.UUID] | None = Field(None, min_length=2, max_length=500)
    target_classroom_id: uuid.UUID | None = None
    class_branch: str | None = Field(None, min_length=1, max_length=20)

    @model_validator(mode="after")
    def validate_target(self):
        targets = (self.student_id, self.student_ids, self.target_classroom_id, self.class_branch)
        if sum(value is not None for value in targets) != 1:
            raise ValueError("Tek bir öğrenci, grup veya sınıf seçin.")
        if self.student_ids and len(set(self.student_ids)) != len(self.student_ids):
            raise ValueError("Aynı öğrenci iki kez seçilemez.")
        return self
