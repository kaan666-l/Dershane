from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, StringConstraints, model_validator

from ..core.config import APP_TZ
from ..models.homework import HomeworkStatus
from .responses import Timestamp


class PlanInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    topic: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    kind: Literal["study", "homework"]
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""
    due_on: date | None = None  # Last day of the homework.

    @model_validator(mode="after")
    def complete(self):
        if self.kind == "homework":
            if not self.note:
                raise ValueError("Ödevde ne yapılacağını yazın.")
            if not self.due_on or self.due_on < datetime.now(APP_TZ).date():
                raise ValueError("Ödevin son gününü bugün veya sonrası olarak seçin.")
        elif self.due_on:
            raise ValueError("Son gün yalnız ödev için seçilir.")
        return self


class PlanEnd(BaseModel):
    model_config = ConfigDict(extra="forbid")

    outcome: Literal["done", "dropped"]


class Answers(BaseModel):
    """One topic added up over the exams that asked it."""
    exams: int
    questions: int
    correct: int
    wrong: int
    blank: int


class Suggestion(Answers):
    topic: str
    missed: int  # Exams with a wrong or blank answer.
    kind: Literal["study", "homework"]


class PlanOut(BaseModel):
    id: UUID
    topic: str
    kind: Literal["study", "homework"]
    note: str
    homework: HomeworkStatus | None
    actor: str
    created_at: Timestamp
    closed_at: Timestamp | None
    outcome: Literal["done", "dropped"] | None
    before: Answers | None
    later: int  # Exams after the approval, whether or not they asked the topic.
    after: Answers | None  # None is not a success. Nobody asked.


class PlanView(BaseModel):
    suggestions: list[Suggestion]  # Only for staff.
    plans: list[PlanOut]
    compared: int  # Recent exams with results by topic. Nothing can repeat in fewer than two.
    manage: bool  # Whether this person may approve and close.
