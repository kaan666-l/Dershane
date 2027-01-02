"""Calls to parents that wait, and their results. The rules are in services/calls.py."""
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import SESSION
from ..dependencies import require_roles
from ..models import User, UserRole
from ..schemas.call_task import Assignee, CallResult, CallTaskOut
from ..schemas.responses import errors
from ..services import calls

router = APIRouter(prefix="/calls", tags=["Calls"], responses=errors(401, 403))
caller = require_roles(list(calls.CALLERS))


@router.get("/", response_model=list[CallTaskOut])
async def list_calls(closed: bool = False, user: User = Depends(caller), db: AsyncSession = SESSION):
    """What waits, the earliest day first. Counsellors and coaches get only their own students."""
    return await calls.tasks(db, user, closed)


@router.post("/{task_id}/results", response_model=CallTaskOut, responses=errors(400, 404, 409))
async def write_result(task_id: UUID, data: CallResult, user: User = Depends(caller), db: AsyncSession = SESSION):
    """With a next day the task waits for that day. Without one it is finished."""
    return await calls.result(db, user, task_id, data)


@router.put("/{task_id}/assignee", response_model=CallTaskOut, responses=errors(404, 409))
async def choose_assignee(task_id: UUID, data: Assignee, user: User = Depends(require_roles([UserRole.MUDUR])), db: AsyncSession = SESSION):
    return await calls.assign(db, user, task_id, data.staff_id)
