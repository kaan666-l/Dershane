"""The line for a taken study hour. Nobody but the manager reads who stands in it."""
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from .responses import Timestamp


class WaitInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    teacher_id: UUID
    subject: str = Field(min_length=2, max_length=200)
    start_datetime: AwareDatetime


class TakenHour(BaseModel):
    start_datetime: Timestamp
    end_datetime: Timestamp
    waiting: int
    mine: bool


class MyWait(BaseModel):
    id: UUID
    teacher: str
    subject: str
    start_datetime: Timestamp
    end_datetime: Timestamp
    place: int
    offered_until: Timestamp | None


class WaitingStudent(BaseModel):
    student: str
    subject: str
    offered_until: Timestamp | None


class WaitingLine(BaseModel):
    teacher: str
    start_datetime: Timestamp
    end_datetime: Timestamp
    students: list[WaitingStudent]
