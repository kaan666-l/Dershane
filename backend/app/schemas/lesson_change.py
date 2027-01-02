"""One week of the timetable with its changes, and what the manager can do about a single hour."""
from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, model_validator

from .responses import Timestamp


class DatedLesson(BaseModel):
    id: str
    lesson_id: UUID
    origin: date  # The day in the weekly timetable. Together with lesson_id it names the hour to change.
    day: date
    start_datetime: Timestamp
    end_datetime: Timestamp
    subject: str
    classroom_id: UUID
    classroom: str
    teacher_id: UUID
    teacher: str
    state: Literal["usual", "teacher", "moved", "cancelled", "left"]
    blocked: str | None
    usual_teacher: str | None  # Only for the manager.
    usual_start: Timestamp | None


class WeekNote(BaseModel):
    day: date
    text: str


class LessonWeek(BaseModel):
    first: date
    hours: list[DatedLesson]
    notes: list[WeekNote]


class AffectedStudy(BaseModel):
    id: UUID
    start_datetime: Timestamp
    end_datetime: Timestamp
    subject: str
    teacher: str


class Affected(BaseModel):
    lessons: list[DatedLesson]
    studies: list[AffectedStudy]


class FreeTeacher(BaseModel):
    id: UUID
    name: str
    branch: str | None
    same_subject: bool
    knows_class: bool
    hours: int  # Lessons, studies and meetings of that day.


class FreeSlot(BaseModel):
    start_datetime: Timestamp
    end_datetime: Timestamp
    with_class: bool  # The class already has lessons on that day.


class ChangeOptions(BaseModel):
    closed: str | None  # The holiday that closes the hour for everybody.
    teachers: list[FreeTeacher]
    slots: list[FreeSlot]


class HourChange(BaseModel):
    """Another teacher, another time, both, or no lesson at all."""
    model_config = ConfigDict(extra="forbid")

    action: Literal["change", "cancel"]
    teacher_id: UUID | None = None
    start_datetime: AwareDatetime | None = None

    @model_validator(mode="after")
    def complete(self):
        if (self.action == "change") != bool(self.teacher_id or self.start_datetime):
            raise ValueError("Derse girecek öğretmeni veya yeni saati seçin.")
        return self
