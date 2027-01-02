"""People who asked for a place and have not registered yet. What happens to them is in services/candidates.py."""
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import SESSION
from ..dependencies import require_roles
from ..models import User, UserRole
from ..schemas.candidate import (
    CandidateFile, CandidateInput, CandidateOut, CandidateStep, Lost, NewCandidate, Permissions, Registered, Registration, Removed,
)
from ..schemas.responses import errors
from ..services import candidates

router = APIRouter(prefix="/candidates", tags=["Candidates"], responses=errors(401, 403))
manager = require_roles([UserRole.MUDUR])


async def saved(db, user, candidate_id):
    await db.commit()
    return await candidates.file(db, user, candidate_id)


@router.get("/", response_model=list[CandidateOut])
async def list_candidates(user: User = Depends(manager), db: AsyncSession = SESSION):
    return await candidates.everyone(db, user)


@router.post("/", response_model=CandidateFile, status_code=201, responses=errors(409))
async def add_candidate(data: NewCandidate, user: User = Depends(manager), db: AsyncSession = SESSION):
    return await saved(db, user, (await candidates.add(db, user, data)).id)


@router.delete("/expired", response_model=Removed)
async def erase_expired_candidates(user: User = Depends(manager), db: AsyncSession = SESSION):
    """Everyone who did not register and whose period, as the institution set it, is over."""
    removed = await candidates.erase_expired(db, user)
    await db.commit()
    return dict(removed=removed)


@router.get("/{candidate_id}", response_model=CandidateFile, responses=errors(404))
async def read_candidate(candidate_id: UUID, user: User = Depends(manager), db: AsyncSession = SESSION):
    return await candidates.file(db, user, candidate_id)


@router.put("/{candidate_id}", response_model=CandidateFile, responses=errors(404, 409))
async def change_candidate(candidate_id: UUID, data: CandidateInput, user: User = Depends(manager), db: AsyncSession = SESSION):
    await candidates.change(db, user, candidate_id, data)
    return await saved(db, user, candidate_id)


@router.delete("/{candidate_id}", status_code=204, responses=errors(404, 409))
async def erase_candidate(candidate_id: UUID, user: User = Depends(manager), db: AsyncSession = SESSION):
    await candidates.erase_one(db, user, candidate_id)
    await db.commit()


@router.post("/{candidate_id}/steps", response_model=CandidateFile, responses=errors(400, 404, 409))
async def add_step(candidate_id: UUID, data: CandidateStep, user: User = Depends(manager), db: AsyncSession = SESSION):
    await candidates.step(db, user, candidate_id, data)
    return await saved(db, user, candidate_id)


@router.put("/{candidate_id}/permissions", response_model=CandidateFile, responses=errors(404))
async def set_permissions(candidate_id: UUID, data: Permissions, user: User = Depends(manager), db: AsyncSession = SESSION):
    await candidates.permit(db, user, candidate_id, data)
    return await saved(db, user, candidate_id)


@router.post("/{candidate_id}/lost", response_model=CandidateFile, responses=errors(404, 409))
async def lose_candidate(candidate_id: UUID, data: Lost, user: User = Depends(manager), db: AsyncSession = SESSION):
    await candidates.lose(db, user, candidate_id, data.reason)
    return await saved(db, user, candidate_id)


@router.post("/{candidate_id}/reopen", response_model=CandidateFile, responses=errors(404, 409))
async def reopen_candidate(candidate_id: UUID, user: User = Depends(manager), db: AsyncSession = SESSION):
    await candidates.reopen(db, user, candidate_id)
    return await saved(db, user, candidate_id)


@router.post("/{candidate_id}/register", response_model=Registered, status_code=201, responses=errors(400, 404, 409))
async def register_candidate(candidate_id: UUID, data: Registration, user: User = Depends(manager), db: AsyncSession = SESSION):
    """Opens the student account from what is already known, and if asked the parent account and the contract."""
    result = await candidates.register(db, user, candidate_id, data)
    await db.commit()
    return result
