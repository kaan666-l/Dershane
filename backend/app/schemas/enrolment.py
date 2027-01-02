from datetime import date, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict

from ..core.config import APP_TZ
from .responses import Timestamp

Kind = Literal["join", "leave"]
State = Literal["waiting", "done", "skipped"]


def near(value):
    if abs(value - datetime.now(APP_TZ).date()) > timedelta(days=366):
        raise ValueError("Kayıt veya ayrılma günü bugünden en çok bir yıl uzak olabilir.")
    return value


Day = Annotated[date, AfterValidator(near)]


class EnrolmentInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NewFile(EnrolmentInput):
    kind: Kind
    on_date: Day


class FileDate(EnrolmentInput):
    on_date: Day


class StepState(EnrolmentInput):
    state: State


class StepView(BaseModel):
    title: str
    source: str
    official: bool
    state: State
    at: Timestamp | None
    by: str | None


class FileView(BaseModel):
    id: UUID
    kind: Kind
    on_date: date
    finished_at: Timestamp | None
    steps: list[StepView]


class WaitingStep(BaseModel):
    file_id: UUID
    number: int
    student_id: UUID
    student: str
    class_branch: str | None
    kind: Kind
    on_date: date
    title: str
    official: bool
