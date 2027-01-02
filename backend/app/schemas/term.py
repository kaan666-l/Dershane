"""Moving a group of students into the next term."""
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .responses import Timestamp

Standing = Literal["graduated", "left", "paused"]


class TermChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    student_ids: set[UUID] = Field(min_length=1, max_length=500)
    action: Literal["continue", "graduated", "left", "paused"]
    classroom_id: UUID | None = None

    @model_validator(mode="after")
    def class_only_when_continuing(self):
        if (self.action == "continue") != bool(self.classroom_id):
            raise ValueError("Devam eden öğrenciler için yeni sınıfı seçin.")
        return self


class TermRow(BaseModel):
    student_id: UUID
    name: str
    class_name: str | None
    remaining: Decimal  # Unpaid instalments. They stay with the student, whatever is decided.
    planned: int        # Studies and meetings that have not started yet.
    problem: str | None


class TermPreview(BaseModel):
    rows: list[TermRow]
    classroom: str | None
    capacity: int | None
    members: int | None  # Students of the new class after the change.


class TermDone(BaseModel):
    changed: int


class StayOut(BaseModel):
    class_name: str | None
    started_at: Timestamp
    ended_at: Timestamp | None
    outcome: Literal["moved", "graduated", "left", "paused"] | None
