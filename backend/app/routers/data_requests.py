"""Requests of people about their own data, and records whose retention period is over."""
from uuid import UUID

from fastapi import APIRouter, Depends, Response
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import SESSION
from ..dependencies import CurrentUser, require_roles
from ..models import User, UserRole
from ..schemas.data_request import (
    Conclusion, ErasurePlan, ExpiredPerson, IdentityCheck, ManagedRequest, MyRequests, OwnRequest, PaperRequest,
)
from ..schemas.responses import XLSX, download, errors
from ..services import data_requests, erasure

router = APIRouter(prefix="/data-requests", tags=["Data Requests"], responses=errors(401))
manager = require_roles([UserRole.MUDUR])


@router.get("/", response_model=list[ManagedRequest], responses=errors(403))
async def read_requests(user: User = Depends(manager), db: AsyncSession = SESSION):
    return await data_requests.overview(db, user.tenant_id)


@router.post("/", response_model=list[ManagedRequest], status_code=201, responses=errors(403, 404, 409))
async def enter_request(data: PaperRequest, user: User = Depends(manager), db: AsyncSession = SESSION):
    await data_requests.enter(db, user, data)
    return await data_requests.overview(db, user.tenant_id)


@router.get("/mine", response_model=MyRequests, responses=errors(403))
async def read_my_requests(user: CurrentUser, db: AsyncSession = SESSION):
    return await data_requests.mine(db, user)


@router.post("/mine", response_model=MyRequests, status_code=201, responses=errors(403, 404, 409))
async def send_request(data: OwnRequest, user: CurrentUser, db: AsyncSession = SESSION):
    await data_requests.apply(db, user, data)
    return await data_requests.mine(db, user)


@router.get("/expired", response_model=list[ExpiredPerson], responses=errors(403))
async def read_expired(user: User = Depends(manager), db: AsyncSession = SESSION):
    return await erasure.expired(db, user.tenant_id)


@router.delete("/expired/{person_id}", status_code=204, responses=errors(403, 404, 409))
async def erase_expired(person_id: UUID, user: User = Depends(manager), db: AsyncSession = SESSION):
    await erasure.erase_expired(db, user, person_id)


@router.put("/{key}/identity", response_model=list[ManagedRequest], responses=errors(403, 404, 409))
async def confirm_identity(key: UUID, data: IdentityCheck, user: User = Depends(manager), db: AsyncSession = SESSION):
    await data_requests.verify(db, user, key, data.how)
    return await data_requests.overview(db, user.tenant_id)


@router.get("/{key}/plan", response_model=ErasurePlan, responses=errors(403, 404, 409))
async def read_plan(key: UUID, user: User = Depends(manager), db: AsyncSession = SESSION):
    return await data_requests.plan(db, user, key)


@router.get("/{key}/copy", response_class=Response, responses=errors(403, 404, 409) | download(XLSX))
async def read_copy(key: UUID, user: User = Depends(manager), db: AsyncSession = SESSION):
    data = await data_requests.copy(db, user, key)
    return Response(data, media_type=XLSX, headers={
        "Content-Disposition": 'attachment; filename="veri-kopyasi.xlsx"', "Cache-Control": "no-store"})


@router.put("/{key}/conclusion", response_model=list[ManagedRequest], responses=errors(403, 404, 409, 422))
async def conclude_request(key: UUID, data: Conclusion, user: User = Depends(manager), db: AsyncSession = SESSION):
    await data_requests.conclude(db, user, key, data)
    return await data_requests.overview(db, user.tenant_id)
