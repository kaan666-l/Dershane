"""Candidates: what is asked for, and what the manager sees."""
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, EmailStr, Field, StringConstraints, model_validator

from .responses import Timestamp
from .student_import import NUMBER

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Line = Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)]
Words = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=900)]
Source = Literal["advice", "web", "social", "phone", "visit", "event", "other"]
Relation = Literal["anne", "baba", "vasi", "diger"]
State = Literal["new", "meeting", "scholarship", "offer", "won", "lost"]
Planned = Literal["call", "meeting", "scholarship"]


class CandidateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    first_name: Name
    last_name: Name
    level: Annotated[str, StringConstraints(strip_whitespace=True, max_length=20)] | None = None
    school: Line | None = None
    contact_first: Name | None = None
    contact_last: Name | None = None
    relation: Relation | None = None
    phone: str | None = Field(None, max_length=25, pattern=r"^\+?[0-9][0-9 ()-]{6,}$")
    email: EmailStr | None = None
    source: Source

    @model_validator(mode="after")
    def reachable(self):
        if not self.phone and not self.email:
            raise ValueError("Telefon veya e-posta yazın.")
        if bool(self.contact_first) != bool(self.contact_last):
            raise ValueError("Velinin adını ve soyadını birlikte yazın.")
        return self


class NewCandidate(CandidateInput):
    separate: bool = False  # Someone with the same name is known. The manager says that this is another person.


class Offer(BaseModel):
    amount: Decimal = Field(gt=0, max_digits=10, decimal_places=2)
    count: int = Field(ge=1, le=24)
    until: date | None = None


class CandidateStep(BaseModel):
    """What was done, and what comes next. Without a next step nothing stays planned."""
    kind: Literal["note", "call", "meeting", "scholarship", "offer"]
    text: Words
    next_kind: Planned | None = None
    next_at: AwareDatetime | None = None
    offer: Offer | None = None

    @model_validator(mode="after")
    def complete(self):
        if bool(self.next_kind) != bool(self.next_at):
            raise ValueError("Sıradaki işin türünü ve zamanını birlikte seçin.")
        if (self.kind == "offer") != bool(self.offer):
            raise ValueError("Teklifin tutarını ve taksit sayısını yazın.")
        return self


class Permissions(BaseModel):
    call: bool
    message: bool
    email: bool
    how: Literal["form", "verbal", "web"]


class Lost(BaseModel):
    reason: Words


class Registration(BaseModel):
    """Only what the candidate record does not hold yet."""
    email: EmailStr
    student_number: str | None = Field(None, max_length=20, pattern=NUMBER)
    classroom_id: UUID | None = None
    parent: bool = False      # Open an account for the contact person as well.
    confirmed: bool = False   # The identity of the parent and the link to the student were checked.
    first_due_date: date | None = None  # Turns the offer into a contract.


class CandidateEventOut(BaseModel):
    kind: str
    text: str
    created_at: Timestamp
    actor: str


class CandidateOut(BaseModel):
    id: UUID
    first_name: str
    last_name: str
    level: str | None
    school: str | None
    contact_first: str | None
    contact_last: str | None
    relation: Relation | None
    phone: str | None
    email: str | None
    source: Source
    state: State
    next_kind: Planned | None
    next_at: Timestamp | None
    offer_amount: Decimal | None
    offer_count: int | None
    offer_until: date | None
    allow_call: bool
    allow_message: bool
    allow_email: bool
    allowed_how: str | None
    allowed_at: Timestamp | None
    student_id: UUID | None
    created_at: Timestamp
    closed_at: Timestamp | None
    expired: bool  # Did not register, and the period the institution set is over.

    model_config = ConfigDict(from_attributes=True)


class CandidateFile(CandidateOut):
    events: list[CandidateEventOut]


class Registered(BaseModel):
    student_id: UUID
    parent_id: UUID | None


class Removed(BaseModel):
    removed: int
