from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

Mark = Literal["present", "late", "absent", "excused"]


class AttendanceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    student_id: UUID
    status: Mark
    note: str | None = Field(default=None, max_length=500)


class AttendanceItem(AttendanceInput):
    session_id: UUID


class AttendanceRow(BaseModel):
    session_id: UUID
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
