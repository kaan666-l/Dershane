"""Papers that students hand in. Only the manager sees them."""
from uuid import UUID

from fastapi import APIRouter, Depends, Path, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import SESSION
from ..dependencies import require_roles
from ..models import User, UserRole
from ..schemas.responses import PDF, download, errors
from ..schemas.student_paper import MissingPapers, PaperOut, PaperState
from ..services import student_papers

router = APIRouter(prefix="/papers", tags=["Papers"], responses=errors(401, 403))
manager = require_roles([UserRole.MUDUR])
KIND = Path(pattern="^[0-9a-f]{8}$")


@router.get("/missing", response_model=list[MissingPapers])
async def read_missing(user: User = Depends(manager), db: AsyncSession = SESSION):
    return await student_papers.missing(db, user.tenant_id)


@router.get("/students/{student_id}", response_model=list[PaperOut], responses=errors(404))
async def read_papers(student_id: UUID, user: User = Depends(manager), db: AsyncSession = SESSION):
    return await student_papers.papers(db, user, student_id)


@router.put("/students/{student_id}/{kind}", response_model=list[PaperOut], responses=errors(404, 409))
async def mark_paper(student_id: UUID, data: PaperState, kind: str = KIND, user: User = Depends(manager), db: AsyncSession = SESSION):
    await student_papers.mark(db, user, student_id, kind, data.state)
    return await student_papers.papers(db, user, student_id)


@router.put("/students/{student_id}/{kind}/file", response_model=list[PaperOut], responses=errors(400, 404, 409, 413, 415, 422, 429, 503))
async def upload_paper(student_id: UUID, file: UploadFile, kind: str = KIND, user: User = Depends(manager), db: AsyncSession = SESSION):
    await student_papers.upload(db, user, student_id, kind, file)
    return await student_papers.papers(db, user, student_id)


@router.get("/{paper_id}/file", response_class=FileResponse, responses=download(PDF) | errors(404, 422, 503))
async def read_paper_file(paper_id: UUID, user: User = Depends(manager), db: AsyncSession = SESSION):
    return await student_papers.read(db, user, paper_id)


@router.delete("/{paper_id}/file", response_model=list[PaperOut], responses=errors(404))
async def remove_paper_file(paper_id: UUID, user: User = Depends(manager), db: AsyncSession = SESSION):
    return await student_papers.papers(db, user, await student_papers.remove(db, user, paper_id, only_file=True))


@router.delete("/{paper_id}", response_model=list[PaperOut], responses=errors(404))
async def remove_paper(paper_id: UUID, user: User = Depends(manager), db: AsyncSession = SESSION):
    return await student_papers.papers(db, user, await student_papers.remove(db, user, paper_id, only_file=False))
