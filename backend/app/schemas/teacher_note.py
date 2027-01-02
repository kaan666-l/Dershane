from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

from ..models.etut import StudySessionStatus
from .study import OpeningSlot

Tag = Literal["Dersteki Gayret", "Ödev Eksikliği", "Sınav Performansı", "Odaklanma", "Etüt Tavsiyesi"]
Text = Annotated[str, Field(min_length=1, max_length=500)]


class NoteInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class NoteText(NoteInput):
    tags: list[Tag] = Field(min_length=1, max_length=5)
    body: Text

    @field_validator("tags")
    @classmethod
    def once(cls, value):
        if len(set(value)) != len(value):
            raise ValueError("Bir etiket iki kez seçilemez.")
        return value


class NoteDraft(NoteText):
    student_id: UUID


class NoteEdit(NoteText):
    version: int


class NoteVersion(NoteInput):
    version: int


class NoteReturn(NoteVersion):
    reason: Text


class StudyRequest(NoteInput):
    start_datetime: AwareDatetime


class Recipient(BaseModel):
    name: str
    read_at: datetime | None = None
    thanked_at: datetime | None = None


class NoteOut(BaseModel):
    id: UUID
    student_id: UUID
    student: str
    class_name: str | None
    teacher: str
    branch: str | None
    tags: list[str]
    body: str
    status: Literal["pending", "approved", "revision"]
    version: int
    reason: str | None
    submitted_at: datetime
    decided_at: datetime | None
    decided_by: str | None
    recipients: list[Recipient]


class ParentNote(BaseModel):
    """What a parent may see. Return reasons, versions and other recipients are never included."""
    id: UUID
    teacher: str
    branch: str | None
    class_name: str | None
    tags: list[str]
    body: str
    approved_at: datetime
    read_at: datetime | None
    thanked_at: datetime | None
    study_status: StudySessionStatus | None
    study_start: datetime | None


class ParentAction(BaseModel):
    read_at: datetime | None
    thanked_at: datetime | None


class StudySlots(BaseModel):
    minutes: int
    slots: list[OpeningSlot]
