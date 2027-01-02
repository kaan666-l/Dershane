"""The next weekly timetable: the draft, what it changes, and the day on which it begins."""
from datetime import date, time
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .responses import Timestamp


class WeeklyLesson(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    teacher_id: UUID
    classroom_id: UUID
    subject: str = Field(min_length=1, max_length=200)
    day_of_week: int = Field(ge=0, le=6)
    start_time: time
    end_time: time

    @field_validator("start_time", "end_time")
    @classmethod
    def local_time(cls, value):
        if value.tzinfo or value.second or value.microsecond:
            raise ValueError("Yerel saati HH:MM olarak girin.")
        return value


class DraftLesson(WeeklyLesson):
    lesson_id: UUID | None = None  # The lesson it was copied from.

    @model_validator(mode="after")
    def ordered(self):
        if self.start_time >= self.end_time:
            raise ValueError("Ders bitişi başlangıçtan sonra olmalı.")
        return self


class NewDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    copy_of: date | None = None  # Any day of the week to copy. Without it the draft is empty.


class DraftInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=1)
    lessons: list[DraftLesson] = Field(max_length=1000)


class DraftLine(DraftLesson):
    classroom: str
    teacher: str


class DraftOut(BaseModel):
    version: int
    lessons: list[DraftLine]
    updated_at: Timestamp
    updated_by: str


class DraftState(BaseModel):
    draft: DraftOut | None


class Publish(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=1)
    starts_on: date


class ChangedLine(BaseModel):
    before: DraftLine
    after: DraftLine


class TimetablePreview(BaseModel):
    version: int
    same: int
    added: list[DraftLine]
    changed: list[ChangedLine]
    removed: list[DraftLine]
    dropped: int  # Changes of single days that end together with their lesson.
    problems: list[str]
    students: int
    teachers: int


class Published(BaseModel):
    starts_on: date
    students: int
    teachers: int
