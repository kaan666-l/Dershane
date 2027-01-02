"""Moving groups of students into the next term, and the classes a student was in."""
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import SESSION
from ..dependencies import require_roles
from ..models import User, UserRole
from ..schemas.responses import errors
from ..schemas.term import StayOut, TermChange, TermDone, TermPreview
from ..services import terms

router = APIRouter(prefix="/users", tags=["Terms"], responses=errors(401, 403))
manager = require_roles([UserRole.MUDUR])


@router.post("/students/term/preview", response_model=TermPreview, responses=errors(404))
async def preview_term(data: TermChange, user: User = Depends(manager), db: AsyncSession = SESSION):
    """Debts, planned studies and obstacles. Nothing is stored."""
    return await terms.preview(db, user, data)


@router.post("/students/term", response_model=TermDone, responses=errors(404, 409))
async def change_term(data: TermChange, user: User = Depends(manager), db: AsyncSession = SESSION):
    changed = await terms.apply(db, user, data)
    await db.commit()
    return dict(changed=changed)


@router.get("/{user_id}/classes", response_model=list[StayOut], responses=errors(404))
async def read_classes(user_id: UUID, user: User = Depends(manager), db: AsyncSession = SESSION):
    return await terms.stays(db, user, user_id)
