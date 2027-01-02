from datetime import datetime, timezone
from typing import Literal
from uuid import UUID
from fastapi import APIRouter, Depends, Form, HTTPException, Response, UploadFile
from fastapi.concurrency import run_in_threadpool
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from backend.app.database import SESSION
from backend.app.dependencies import require_roles
from backend.app.models import User, UserRole
from backend.app.routers.homework import HomeworkCreate, write_homework
from backend.app.routers.parent import require_child
from backend.app.dependencies import CurrentUser
from .models import PracticeExam
from .schemas import BulkPreview, BulkResult, BulkSave, ExamInput, ExamPreview, ExamResult, Resolution
from .services import NEWEST_FIRST, GuidanceService
from ..services import bulk_exams, exam_layouts, exam_uploads, study_plans
from ..services.staff_scope import limit, require_students
from ..services.uploads import receive
from ..services.exam_files import MAX_PDF, exam_template, parse_exam, same_person
from ..schemas.exam_layout import Columns, LayoutInput, LayoutOut
from ..schemas.exam_upload import UploadEnd, UploadOut
from ..schemas.institution import Rules, preferences
from ..schemas.responses import CSV, XLSX, download as file_docs, errors
from ..schemas.study_plan import PlanEnd, PlanInput, PlanOut, PlanView
from backend.app.guidance.models import StudentRiskLog
from backend.app.guidance.schemas import RiskLogResponse

router = APIRouter(prefix="/api/v1/guidance", tags=["Guidance & Risk Analytics"], responses=errors(401, 403))

guidance = [UserRole.MUDUR, UserRole.REHBERLIKCI, UserRole.OGRENCI_KOCU]
exam_staff = [*guidance, UserRole.OGRETMEN]


@router.get("/risks", response_model=list[RiskLogResponse], response_model_exclude_none=True)
async def list_risky_students(
    db: AsyncSession = SESSION,
    current_user = Depends(require_roles(guidance)),
    resolved: bool = False,
):
    """Risk altındaki (not düşüşü veya devamsızlık sorunu olan) öğrencileri listeler. Personel yalnız kendi öğrencilerini görür."""
    result = await db.execute(
        limit(select(StudentRiskLog).where(
            StudentRiskLog.tenant_id == current_user.tenant_id,
            StudentRiskLog.is_deleted.is_(False),
            StudentRiskLog.is_resolved.is_(resolved)
        ), current_user, StudentRiskLog.student_id)
    )
    return result.scalars().all()


@router.patch("/risks/{risk_id}/resolve", response_model=RiskLogResponse, responses=errors(404, 409))
async def resolve_risk(risk_id: UUID, data: Resolution, user: User = Depends(require_roles(guidance)),
                       db: AsyncSession = SESSION):
    risk = await db.scalar(limit(select(StudentRiskLog).where(
        StudentRiskLog.id == risk_id, StudentRiskLog.tenant_id == user.tenant_id,
        StudentRiskLog.is_deleted.is_(False)), user, StudentRiskLog.student_id).with_for_update())
    if not risk:
        raise HTTPException(404, "Risk kaydı bulunamadı.")
    if risk.is_resolved:
        raise HTTPException(409, "Kayıt daha önce çözüldü.")
    risk.is_resolved = True
    risk.resolution = data.note
    risk.resolved_by = user.id
    risk.resolved_at = datetime.now(timezone.utc)
    await db.commit()
    return risk


def exam_list(tenant_id, student_id):
    return select(PracticeExam).where(
        PracticeExam.tenant_id == tenant_id, PracticeExam.student_id == student_id,
    ).order_by(*NEWEST_FIRST)


@router.get("/exams/template", response_class=Response, responses=file_docs(CSV, XLSX))
async def download_template(extension: Literal["csv", "xlsx"], _: User = Depends(require_roles(exam_staff))):
    return await run_in_threadpool(exam_template, extension)


@router.post("/exams/preview", response_model=ExamPreview, responses=errors(400, 404, 413, 415, 422, 429, 503))
async def preview_exam(file: UploadFile, student_id: UUID = Form(...),
                       user: User = Depends(require_roles(exam_staff)), db: AsyncSession = SESSION):
    """Read a result file for review. Nothing is stored until the reviewed result is posted."""
    await require_students(db, user, [student_id])
    student = (await db.execute(select(User.first_name, User.last_name).where(
        User.id == student_id, User.tenant_id == user.tenant_id, User.role == UserRole.OGRENCI,
        User.is_active.is_(True), User.is_deleted.is_(False)))).one_or_none()
    if not student:
        raise HTTPException(404, "Aktif öğrenci bulunamadı.")
    data, _ = await receive(db, user, file, MAX_PDF)
    result = await run_in_threadpool(parse_exam, file.filename or "", data)
    checked = same_person(result["student_name"], *student) if result["student_name"] else None
    if checked is False:
        raise HTTPException(422, "Belgedeki öğrenci seçili öğrenciyle eşleşmiyor. Öğrenciyi ve dosyayı kontrol edin.")
    rules = Rules(**(await preferences(db, user.tenant_id)).get("rules", {}))
    return dict(**result, name_checked=bool(checked), divisor=rules.divisor)


@router.get("/exams/bulk-template", response_class=Response, responses=file_docs(CSV, XLSX))
async def download_bulk_template(extension: Literal["csv", "xlsx"], _: User = Depends(require_roles(exam_staff))):
    return await run_in_threadpool(bulk_exams.bulk_template, extension)


@router.post("/exams/bulk/preview", response_model=BulkPreview, responses=errors(400, 413, 415, 422, 429, 503))
async def preview_bulk(file: UploadFile, numbers: bool = Form(True), user: User = Depends(require_roles(exam_staff)),
                       db: AsyncSession = SESSION):
    """Read one exam of many students and propose matches. Nothing is stored. numbers=false: the document has its own numbers."""
    data, _ = await receive(db, user, file, MAX_PDF)
    preview, _ = await bulk_exams.read(db, user, file.filename or "", data, numbers)
    return preview


@router.post("/exams/bulk/columns", response_model=Columns, responses=errors(400, 413, 415, 422, 429, 503))
async def bulk_columns(file: UploadFile, line: int | None = Form(None, ge=0), above: bool = Form(False),
                       user: User = Depends(require_roles(exam_staff)), db: AsyncSession = SESSION):
    """The first rows of a list with other columns, and what its titles seem to mean. Nothing is stored."""
    data, _ = await receive(db, user, file, MAX_PDF)
    rows = await run_in_threadpool(bulk_exams.sheet, file.filename or "", data)
    return await exam_layouts.explain(db, user.tenant_id, rows, line, above)


@router.get("/exams/layouts", response_model=list[LayoutOut])
async def list_layouts(user: User = Depends(require_roles(exam_staff)), db: AsyncSession = SESSION):
    return await exam_layouts.everyone(db, user)


@router.post("/exams/layouts", response_model=LayoutOut, status_code=201, responses=errors(400, 409, 413, 415, 422, 429, 503))
async def save_layout(file: UploadFile, payload: str = Form(...), user: User = Depends(require_roles(exam_staff)),
                      db: AsyncSession = SESSION):
    """What the columns of this file mean. Every later file with the same titles is read the same way."""
    try:
        form = LayoutInput.model_validate_json(payload)
    except ValidationError as exc:
        raise HTTPException(422, next((str(error["ctx"]["error"]) for error in exc.errors() if error["type"] == "value_error"),
                                      "Düzenin adını ve sütun seçimlerini kontrol edin.")) from None
    data, _ = await receive(db, user, file, MAX_PDF)
    return await bulk_exams.explain(db, user, file.filename or "", data, form)


@router.delete("/exams/layouts/{layout_id}", status_code=204, responses=errors(404))
async def delete_layout(layout_id: UUID, user: User = Depends(require_roles(exam_staff)), db: AsyncSession = SESSION):
    await exam_layouts.forget(db, user, layout_id)
    await db.commit()


@router.post("/exams/bulk", response_model=BulkResult, status_code=201, responses=errors(400, 404, 409, 413, 415, 422, 429, 503))
async def save_bulk(file: UploadFile, payload: str = Form(...), user: User = Depends(require_roles(exam_staff)),
                    db: AsyncSession = SESSION):
    try:
        form = BulkSave.model_validate_json(payload)
    except ValidationError:
        raise HTTPException(422, "Deneme adını, tarihini ve öğrenci seçimlerini kontrol edin.") from None
    data, _ = await receive(db, user, file, MAX_PDF)
    return await bulk_exams.save(db, user, file.filename or "", data, form)


@router.get("/exams/uploads", response_model=list[UploadOut])
async def list_uploads(user: User = Depends(require_roles(exam_staff)), db: AsyncSession = SESSION):
    return await exam_uploads.everyone(db, user)


@router.post("/exams/uploads/{upload_id}/take-back", response_model=UploadOut, responses=errors(404, 409))
async def take_back_upload(upload_id: UUID, data: UploadEnd, user: User = Depends(require_roles(exam_staff)),
                           db: AsyncSession = SESSION):
    """Every result of one file goes at once. Other exams stay and warnings are worked out again."""
    return await exam_uploads.take_back(db, user, upload_id, data.reason)


async def require_reader(db, user, student_id):
    """The student, a parent with the right to the lessons, and the staff responsible for the student."""
    if user.role == UserRole.VELI:
        await require_child(db, user, student_id)
    elif user.role not in exam_staff and not (user.role == UserRole.OGRENCI and user.id == student_id):
        raise HTTPException(403, "Bu öğrencinin sınavlarını göremezsiniz.")
    elif user.role in exam_staff:
        await require_students(db, user, [student_id])


@router.get("/exams/{student_id}", response_model=list[ExamResult], responses=errors(404))
async def results(student_id: UUID, user: CurrentUser, db: AsyncSession = SESSION):
    await require_reader(db, user, student_id)
    return (await db.scalars(exam_list(user.tenant_id, student_id))).all()


@router.get("/exams/{student_id}/plan", response_model=PlanView, responses=errors(404))
async def read_plan(student_id: UUID, user: CurrentUser, db: AsyncSession = SESSION):
    """Approved work with its effect in later exams. Suggestions nobody approved are shown to staff only."""
    await require_reader(db, user, student_id)
    return await study_plans.view(db, user, student_id, staff=user.role in exam_staff)


@router.post("/exams/{student_id}/plan", response_model=PlanOut, status_code=201, responses=errors(404, 409))
async def approve_plan(student_id: UUID, data: PlanInput, user: User = Depends(require_roles(study_plans.PLANNERS)),
                       db: AsyncSession = SESSION):
    """Approve a suggestion as a proposal for a study session or as real homework. Both are stored together or not at all."""
    await require_students(db, user, [student_id])

    async def give(title, text, due):
        return await write_homework(HomeworkCreate(title=title, description=text, due_date=due, student_ids=[student_id]), user, db)

    return await study_plans.approve(db, user, student_id, data, give)


@router.post("/exams/plans/{plan_id}/close", response_model=PlanOut, responses=errors(404, 409))
async def close_plan(plan_id: UUID, data: PlanEnd, user: User = Depends(require_roles(study_plans.PLANNERS)),
                     db: AsyncSession = SESSION):
    return await study_plans.close(db, user, plan_id, data.outcome)


@router.post("/exams", response_model=ExamResult, status_code=201, responses=errors(404, 409))
async def save_exam(data: ExamInput, user: User = Depends(require_roles(exam_staff)),
                    db: AsyncSession = SESSION):
    await require_students(db, user, [data.student_id])
    student = await db.scalar(select(User.id).where(
        User.id == data.student_id, User.tenant_id == user.tenant_id, User.role == UserRole.OGRENCI,
        User.is_active.is_(True), User.is_deleted.is_(False)
    ).with_for_update())
    if not student:
        raise HTTPException(404, "Aktif öğrenci bulunamadı.")
    rules = Rules(**(await preferences(db, user.tenant_id)).get("rules", {}))
    exam = PracticeExam(tenant_id=user.tenant_id, divisor=rules.divisor, upload_id=await exam_uploads.add(db, user, data, 1), **data.model_dump())
    db.add(exam)
    try:
        await db.flush()
    except IntegrityError as exc:
        if exc.orig.sqlstate == "23505":
            raise HTTPException(409, "Bu isim ve tarihte bir deneme zaten var.") from exc
        raise
    await GuidanceService.analyze_students(db, user.tenant_id, [student], rules)
    await db.commit()
    return exam
