"""Explicit consent, apart from the privacy notice. What an answer means is in services/consents.py."""
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import SESSION
from ..dependencies import require_roles
from ..models import User, UserRole
from ..schemas.responses import Timestamp, errors
from ..services import consents

router = APIRouter(prefix="/consents", tags=["Consents"], responses=errors(401, 403))
manager = require_roles([UserRole.MUDUR])
family = require_roles([UserRole.OGRENCI, UserRole.VELI])


class ConsentText(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str = Field(min_length=3, max_length=100)
    text: str = Field(min_length=20, max_length=3000)


class Answer(BaseModel):
    student_id: UUID
    given: bool


class MyAnswer(BaseModel):
    student_id: UUID
    name: str
    given: bool | None
    answered_at: Timestamp | None


class MyConsent(BaseModel):
    key: UUID
    title: str
    text: str
    students: list[MyAnswer]


class GivenAnswer(BaseModel):
    name: str
    parent: bool
    checked: bool       # The link between the parent and the student was checked by the institution.
    given: bool
    answered_at: Timestamp


class StudentState(BaseModel):
    student_id: UUID
    name: str
    class_branch: str | None
    state: Literal["given", "student_only", "refused", "waiting"]
    answers: list[GivenAnswer]


class ConsentOverview(BaseModel):
    key: UUID
    title: str
    text: str
    created_at: Timestamp
    closed_at: Timestamp | None
    students: list[StudentState]


@router.get("/", response_model=list[ConsentOverview])
async def read_consents(user: User = Depends(manager), db: AsyncSession = SESSION):
    return await consents.overview(db, user.tenant_id)


@router.post("/", response_model=list[ConsentOverview], status_code=201, responses=errors(409))
async def publish_consent(data: ConsentText, user: User = Depends(manager), db: AsyncSession = SESSION):
    await consents.publish(db, user, data)
    return await consents.overview(db, user.tenant_id)


@router.get("/mine", response_model=list[MyConsent])
async def read_my_consents(user: User = Depends(family), db: AsyncSession = SESSION):
    return await consents.mine(db, user)


@router.delete("/{key}", status_code=204, responses=errors(404))
async def close_consent(key: UUID, user: User = Depends(manager), db: AsyncSession = SESSION):
    await consents.close(db, user, key)


@router.put("/{key}/answer", response_model=list[MyConsent], responses=errors(404))
async def answer_consent(key: UUID, data: Answer, user: User = Depends(family), db: AsyncSession = SESSION):
    return await consents.answer(db, user, key, data.student_id, data.given)
