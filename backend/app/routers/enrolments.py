"""Registration and departure files of students. The lists themselves are institution settings."""
from uuid import UUID

from fastapi import APIRouter, Depends, Path
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import SESSION
from ..dependencies import require_roles
from ..models import User, UserRole
from ..schemas.enrolment import FileDate, FileView, NewFile, StepState, WaitingStep
from ..schemas.responses import errors
from ..services import enrolment

router = APIRouter(prefix="/enrolments", tags=["Enrolments"], responses=errors(401, 403))
manager = require_roles([UserRole.MUDUR])


@router.get("/waiting", response_model=list[WaitingStep])
async def read_waiting(user: User = Depends(manager), db: AsyncSession = SESSION):
    return await enrolment.waiting(db, user.tenant_id)


@router.get("/students/{student_id}", response_model=list[FileView], responses=errors(404))
async def read_files(student_id: UUID, user: User = Depends(manager), db: AsyncSession = SESSION):
    return await enrolment.files(db, user, student_id)


@router.post("/students/{student_id}", response_model=list[FileView], status_code=201, responses=errors(404, 409))
async def open_file(student_id: UUID, data: NewFile, user: User = Depends(manager), db: AsyncSession = SESSION):
    await enrolment.start(db, user, student_id, data.kind, data.on_date)
    return await enrolment.files(db, user, student_id)


@router.put("/{file_id}/date", response_model=list[FileView], responses=errors(404))
async def change_date(file_id: UUID, data: FileDate, user: User = Depends(manager), db: AsyncSession = SESSION):
    return await enrolment.files(db, user, await enrolment.set_date(db, user, file_id, data.on_date))


@router.put("/{file_id}/steps/{number}", response_model=list[FileView], responses=errors(404, 409))
async def mark_step(file_id: UUID, data: StepState, number: int = Path(ge=0, le=99), user: User = Depends(manager),
                    db: AsyncSession = SESSION):
    return await enrolment.files(db, user, await enrolment.mark(db, user, file_id, number, data.state))


@router.delete("/{file_id}", status_code=204, responses=errors(404, 409))
async def remove_file(file_id: UUID, user: User = Depends(manager), db: AsyncSession = SESSION):
    await enrolment.remove(db, user, file_id)
