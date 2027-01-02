"""The line for a study hour that somebody else has."""
from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import SESSION
from ..dependencies import require_roles
from ..models import User, UserRole
from ..schemas.responses import errors
from ..schemas.study import StudySessionOut
from ..schemas.study_wait import MyWait, TakenHour, WaitingLine, WaitInput
from ..services import study_waits
from .study_sessions import commit_session

router = APIRouter(prefix="/study-sessions/waiting", tags=["Study Sessions"], responses=errors(401, 403))
student = require_roles([UserRole.OGRENCI])


@router.get("", response_model=list[MyWait])
async def my_waits(actor: User = Depends(student), db: AsyncSession = SESSION):
    return await study_waits.mine(db, actor)


@router.get("/hours", response_model=list[TakenHour], responses=errors(404))
async def taken_hours(teacher_id: UUID, day: date, actor: User = Depends(student), db: AsyncSession = SESSION):
    """Hours of one day that somebody else has. Free hours are in /availability/openings."""
    return await study_waits.hours(db, actor, teacher_id, day)


@router.get("/lines", response_model=list[WaitingLine])
async def waiting_lines(actor: User = Depends(require_roles([UserRole.MUDUR])), db: AsyncSession = SESSION):
    return await study_waits.lines(db, actor.tenant_id)


@router.post("", status_code=204, responses=errors(400, 404, 409, 422))
async def join_line(data: WaitInput, actor: User = Depends(student), db: AsyncSession = SESSION):
    await study_waits.join(db, actor, data)


@router.post("/{wait_id}/accept", response_model=StudySessionOut, status_code=201, responses=errors(400, 404, 409))
async def accept_offer(wait_id: UUID, actor: User = Depends(student), db: AsyncSession = SESSION):
    """Sends the request for the hour that was kept. Like every request it waits for the approval of the coach."""
    session = await study_waits.accept(db, actor, wait_id)
    return await commit_session(db, session, actor.tenant_id)


@router.delete("/{wait_id}", status_code=204, responses=errors(404))
async def leave_line(wait_id: UUID, actor: User = Depends(student), db: AsyncSession = SESSION):
    """Leaves the line, or turns the offer down. The next one is asked at once."""
    await study_waits.leave(db, actor, wait_id)
