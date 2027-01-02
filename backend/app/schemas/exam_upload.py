from datetime import date
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, StringConstraints

from .responses import Timestamp


class UploadEnd(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=300)]


class UploadOut(BaseModel):
    id: UUID
    title: str
    exam_date: date
    file_name: str | None
    students: int
    student: str | None  # Name for the result of one student, while it is there.
    corrects: UUID | None
    actor: str
    created_at: Timestamp
    withdrawn_at: Timestamp | None
    withdrawn_by: str | None
    reason: str | None
