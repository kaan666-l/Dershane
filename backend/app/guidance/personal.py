"""Exams a student uploads for their own use. No path or body field can name another student."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response, UploadFile
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import get_db_session
from ..dependencies import require_roles
from ..models import User, UserRole
from ..schemas.institution import Rules, preferences
from ..schemas.responses import CSV, XLSX, download as file_docs, errors
from ..services.exam_files import MAX_PDF, exam_template, parse_exam, same_person
from ..services.uploads import receive
from .models import PersonalExam
from .schemas import ExamPreview, ExamResult, PersonalExamInput

router = APIRouter(prefix="/my-exams", tags=["Personal Exams"], responses=errors(401, 403))
student = require_roles([UserRole.OGRENCI])


async def divisor(db, tenant):
    return Rules(**(await preferences(db, tenant)).get("rules", {})).divisor


@router.get("/", response_model=list[ExamResult])
async def my_exams(user: User = Depends(student), db: AsyncSession = Depends(get_db_session)):
    return (await db.scalars(select(PersonalExam).where(
        PersonalExam.tenant_id == user.tenant_id, PersonalExam.student_id == user.id,
    ).order_by(PersonalExam.exam_date.desc(), PersonalExam.created_at.desc()))).all()


@router.get("/template", response_class=Response, responses=file_docs(CSV, XLSX))
async def my_template(extension: Literal["csv", "xlsx"], _: User = Depends(student)):
    return await run_in_threadpool(exam_template, extension)


@router.post("/preview", response_model=ExamPreview, responses=errors(400, 413, 415, 422, 429, 503))
async def preview_my_exam(file: UploadFile, user: User = Depends(student), db: AsyncSession = Depends(get_db_session)):
    """Read the student's own document. Nothing is stored until the reviewed result is posted."""
    data, _ = await receive(db, user, file, MAX_PDF)
    result = await run_in_threadpool(parse_exam, file.filename or "", data)
    checked = same_person(result["student_name"], user.first_name, user.last_name) if result["student_name"] else None
    if checked is False:
        raise HTTPException(422, "Belgedeki ad sizin adınızla eşleşmiyor. Yalnız kendi denemenizi yükleyin.")
    return dict(**result, name_checked=bool(checked), divisor=await divisor(db, user.tenant_id))


@router.post("/", response_model=ExamResult, status_code=201, responses=errors(409))
async def save_my_exam(data: PersonalExamInput, user: User = Depends(student), db: AsyncSession = Depends(get_db_session)):
    exam = PersonalExam(tenant_id=user.tenant_id, student_id=user.id, divisor=await divisor(db, user.tenant_id),
                        **data.model_dump())
    db.add(exam)
    try:
        await db.flush()
    except IntegrityError as exc:
        if exc.orig.sqlstate == "23505":
            raise HTTPException(409, "Bu isim ve tarihte bir denemeniz zaten var.") from exc
        raise
    result = ExamResult.model_validate(exam)
    await db.commit()
    return result
