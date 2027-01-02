"""Critical teacher notes: teacher → manager approval → linked parents."""
from datetime import date, datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Query
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import get_db_session
from ..dependencies import require_roles
from ..models import User, UserRole
from ..models.etut import StudySessionStatus
from ..models.teacher_note import TeacherNote
from ..schemas.responses import errors
from ..schemas.teacher_note import (
    NoteDraft, NoteEdit, NoteOut, NoteReturn, NoteVersion, ParentAction, ParentNote, StudyRequest, StudySlots,
)
from ..services import teacher_notes
from .parent import require_child

router = APIRouter(prefix="/teacher-notes", tags=["Teacher Notes"], responses=errors(401, 403))
teacher = require_roles([UserRole.OGRETMEN])
manager = require_roles([UserRole.MUDUR])
parent = require_roles([UserRole.VELI])


class PendingCount(BaseModel):
    count: int


class RequestedStudy(BaseModel):
    study_status: StudySessionStatus
    study_start: datetime


@router.post("/", response_model=NoteOut, status_code=201, responses=errors(404))
async def submit_note(data: NoteDraft, actor: User = Depends(teacher), db: AsyncSession = Depends(get_db_session)):
    return await teacher_notes.submit(db, actor, data)


@router.get("/mine", response_model=list[NoteOut])
async def my_notes(limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0),
                   actor: User = Depends(teacher), db: AsyncSession = Depends(get_db_session)):
    return await teacher_notes.listing(db, actor.tenant_id, TeacherNote.teacher_id == actor.id, limit=limit, offset=offset)


@router.put("/{note_id}", response_model=NoteOut, responses=errors(404, 409))
async def resubmit_note(note_id: UUID, data: NoteDraft, actor: User = Depends(teacher),
                        db: AsyncSession = Depends(get_db_session)):
    return await teacher_notes.resubmit(db, actor, note_id, data)


@router.get("/pending-count", response_model=PendingCount)
async def count_pending(actor: User = Depends(manager), db: AsyncSession = Depends(get_db_session)):
    return {"count": await teacher_notes.pending_count(db, actor.tenant_id)}


@router.get("/review", response_model=list[NoteOut])
async def review_notes(status: Literal["pending", "approved", "revision"] = "pending",
                       limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0),
                       actor: User = Depends(manager), db: AsyncSession = Depends(get_db_session)):
    return await teacher_notes.listing(db, actor.tenant_id, TeacherNote.status == status,
                                       oldest=status == "pending", limit=limit, offset=offset)


@router.put("/{note_id}/text", response_model=NoteOut, responses=errors(404, 409))
async def edit_note(note_id: UUID, data: NoteEdit, actor: User = Depends(manager), db: AsyncSession = Depends(get_db_session)):
    return await teacher_notes.edit(db, actor, note_id, data)


@router.post("/{note_id}/approve", response_model=NoteOut, responses=errors(404, 409))
async def approve_note(note_id: UUID, data: NoteVersion, background: BackgroundTasks,
                       actor: User = Depends(manager), db: AsyncSession = Depends(get_db_session)):
    return await teacher_notes.approve(db, actor, note_id, data, background)


@router.post("/{note_id}/return", response_model=NoteOut, responses=errors(404, 409))
async def return_note(note_id: UUID, data: NoteReturn, actor: User = Depends(manager),
                      db: AsyncSession = Depends(get_db_session)):
    return await teacher_notes.give_back(db, actor, note_id, data)


@router.get("/child/{student_id}", response_model=list[ParentNote])
async def child_notes(student_id: UUID, actor: User = Depends(parent), db: AsyncSession = Depends(get_db_session)):
    await require_child(db, actor, student_id)
    return await teacher_notes.for_child(db, actor, student_id)


@router.post("/{note_id}/read", response_model=ParentAction, responses=errors(404))
async def read_note(note_id: UUID, actor: User = Depends(parent), db: AsyncSession = Depends(get_db_session)):
    recipient = await teacher_notes.mark_read(db, actor, note_id)
    return dict(read_at=recipient.read_at, thanked_at=recipient.thanked_at)


@router.post("/{note_id}/thank", response_model=ParentAction, responses=errors(404))
async def thank_teacher(note_id: UUID, actor: User = Depends(parent), db: AsyncSession = Depends(get_db_session)):
    recipient = await teacher_notes.thank(db, actor, note_id)
    return dict(read_at=recipient.read_at, thanked_at=recipient.thanked_at)


@router.get("/{note_id}/openings", response_model=StudySlots, responses=errors(404))
async def study_openings(note_id: UUID, day: date, actor: User = Depends(parent), db: AsyncSession = Depends(get_db_session)):
    return await teacher_notes.study_slots(db, actor, note_id, day)


@router.post("/{note_id}/study-request", response_model=RequestedStudy, status_code=201,
             responses=errors(400, 404, 409, 422))
async def request_study(note_id: UUID, data: StudyRequest, actor: User = Depends(parent),
                        db: AsyncSession = Depends(get_db_session)):
    return await teacher_notes.request_study(db, actor, note_id, data)
