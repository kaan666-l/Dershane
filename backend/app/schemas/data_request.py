from datetime import date, datetime, timedelta
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ..core.config import APP_TZ
from .responses import Timestamp

Kind = Literal["access", "correct", "erase", "object"]
DAYS = 30  # KVKK m. 13/2: en geç otuz gün.


class RequestInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class OwnRequest(RequestInput):
    person_id: UUID
    kind: Kind
    detail: str = Field("", max_length=1000)

    @model_validator(mode="after")
    def explained(self):
        if self.kind in ("correct", "object") and len(self.detail) < 10:
            raise ValueError("Neyin düzeltilmesini veya neye itiraz edildiğini yazın.")
        return self


class PaperRequest(OwnRequest):
    requester_name: str = Field("", max_length=120)
    received_on: date

    @field_validator("received_on")
    @classmethod
    def recent(cls, value):
        today = datetime.now(APP_TZ).date()
        if not today - timedelta(days=365) <= value <= today:
            raise ValueError("Başvurunun geldiği gün bugün veya son bir yıl içinde olmalı.")
        return value


class IdentityCheck(RequestInput):
    how: Literal["document", "registered"]


class Conclusion(RequestInput):
    accepted: bool
    answer: str = Field("", max_length=1000)
    parents: bool = False

    @model_validator(mode="after")
    def reasoned(self):
        if not self.accepted and len(self.answer) < 10:
            raise ValueError("Başvurunun neden kabul edilmediğini yazın.")
        return self


class RequestView(BaseModel):
    id: UUID
    kind: Kind
    detail: str | None
    received_on: date
    due_on: date
    state: Literal["open", "answered", "refused"]
    answer: str | None
    closed_at: Timestamp | None


class MyRequest(RequestView):
    person: str


class ManagedRequest(MyRequest):
    person_id: UUID
    role: str
    requester: str | None        # Empty when people apply for themselves.
    from_account: bool
    verified_at: Timestamp | None
    verified_by: str | None
    verified_how: Literal["account", "document", "registered"] | None
    closed_by: str | None


class Person(BaseModel):
    id: UUID
    name: str


class MyRequests(BaseModel):
    people: list[Person]
    items: list[MyRequest]


class ErasureStep(BaseModel):
    part: str
    title: str
    rows: int
    keep_until: date | None


class ErasurePlan(BaseModel):
    person_id: UUID
    name: str
    obstacles: list[str]
    steps: list[ErasureStep]
    keeps_name: bool
    parents: list[str]
    reach: list[str]             # Where to send the answer. Gone once the data is erased.


class ExpiredPart(BaseModel):
    part: str
    title: str


class ExpiredPerson(BaseModel):
    person_id: UUID
    name: str
    role: str
    left_at: Timestamp
    parts: list[ExpiredPart]
