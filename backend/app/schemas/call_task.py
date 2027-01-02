"""Calls to parents: the list, the result of a call, and who makes it."""
from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, StringConstraints, model_validator

from .responses import Timestamp

State = Literal["open", "done", "withdrawn"]
Result = Literal["reached", "missed"]


class CallResult(BaseModel):
    """Either the day of the next call, or the end of the task."""
    model_config = ConfigDict(extra="forbid")

    result: Result
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=900)] | None = None
    next_on: date | None = None

    @model_validator(mode="after")
    def explained(self):
        if not self.text and (self.result == "reached" or not self.next_on):
            raise ValueError("Görüşmenin sonucunu yazın.")
        return self


class Assignee(BaseModel):
    model_config = ConfigDict(extra="forbid")

    staff_id: UUID | None


class AbsentHour(BaseModel):
    kind: Literal["lesson", "study"]
    subject: str
    start: Timestamp


class CallNoteOut(BaseModel):
    result: Result
    text: str | None
    next_on: date | None
    actor: str
    created_at: Timestamp


class Contact(BaseModel):
    name: str
    relation: str | None
    phone: str | None


class Person(BaseModel):
    id: UUID
    name: str


class CallTaskOut(BaseModel):
    id: UUID
    student_id: UUID
    student: str
    class_branch: str | None
    state: State
    due_on: date
    assignee: Person | None
    opened_at: Timestamp
    closed_at: Timestamp | None
    events: list[AbsentHour]
    notes: list[CallNoteOut]
    contacts: list[Contact]
    staff: list[Person]  # Who can be asked to call. Only the manager chooses, so only the manager gets it.
