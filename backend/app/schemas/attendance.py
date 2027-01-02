from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

Mark = Literal["present", "late", "absent", "excused"]


class AttendanceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    student_id: UUID
    status: Mark
    note: str | None = Field(default=None, max_length=500)
    reason: str | None = Field(default=None, max_length=300)  # Needed to change a saved mark after the hour has ended.


class AttendanceItem(AttendanceInput):
    session_id: UUID


class LessonItem(AttendanceInput):
    lesson_id: UUID
    day: date


class CorrectionOut(BaseModel):
    old: Mark
    new: Mark
    reason: str | None
    by: str
    at: datetime


class RollRow(BaseModel):
    student_id: UUID
    student_name: str
    subject: str
    start_datetime: datetime
    end_datetime: datetime
    class_branch: str | None
    classroom: str | None
    status: Mark | None
    note: str | None
    editable: bool
    blocked_reason: str | None = None
    correction: CorrectionOut | None = None  # Son düzeltme.


class AttendanceRow(RollRow):
    session_id: UUID


class LessonRow(RollRow):
    lesson_id: UUID
    day: date
    teacher: str


class SheetHour(BaseModel):
    start_datetime: datetime
    end_datetime: datetime
    subject: str
    teacher: str


class SheetStudent(BaseModel):
    name: str
    number: str | None


class RollSheet(BaseModel):
    """One class on one day, without marks."""
    day: date
    classroom: str
    hours: list[SheetHour]
    students: list[SheetStudent]


class MissingRoll(BaseModel):
    kind: Literal["lesson", "study"]
    id: UUID
    day: date
    start_datetime: datetime
    end_datetime: datetime
    subject: str
    teacher: str
    place: str | None
    students: int
    unmarked: int
