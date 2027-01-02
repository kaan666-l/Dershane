"""Papers of students: what was handed in, what is missing."""
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from .responses import Timestamp


class PaperState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    state: Literal["received", "exempt"]


class PaperFile(BaseModel):
    name: str
    size: int


class PaperOut(BaseModel):
    paper_id: UUID | None  # None while nobody handed it in.
    kind: str
    title: str
    term: str
    state: Literal["missing", "received", "exempt"]
    asked: bool            # False for papers of earlier terms and of kinds that are not asked for any more.
    file: PaperFile | None
    by: str | None
    at: Timestamp | None


class MissingPapers(BaseModel):
    student_id: UUID
    student: str
    class_branch: str | None
    titles: list[str]
