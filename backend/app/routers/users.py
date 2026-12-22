"""
Kullanıcı Endpoint'leri (`app/routers/users.py`)
================================================================
"""

from __future__ import annotations

import csv
import uuid
from datetime import date, datetime, time, timedelta
from hashlib import sha256
from io import StringIO
from secrets import token_urlsafe
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy import String, cast, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.audit import AuditLog, NOTICE, NOTICE_VERSION, record
from ..core.config import APP_TZ
from ..schemas.institution import current_policy
from ..services.institution import logo_key
from ..database import get_db_session
from ..dependencies import CurrentUser, require_roles
from ..models.classroom import Classroom
from ..models import Tenant, User, UserRole, StudentParent, StudentProfile, TeacherProfile
from ..security import get_password_hash
from ..services.student_files import MAX_BYTES, export_students, parse_students

router = APIRouter(prefix="/users", tags=["users"])


class UserOut(BaseModel):
    """API'ye dışa açılan kullanıcı temsili (Branş ve Seviye desteğiyle)."""
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tenant_id: uuid.UUID
    classroom_name: str | None = None
    first_name: str
    last_name: str
    email: str
    phone: Optional[str] = None
    role: UserRole
    is_active: bool
    email_verified: bool | None = None
    branch: Optional[str] = None        # Öğretmen ise branşı
    grade_level: Optional[int] = None
    class_branch: Optional[str] = None
    classroom_id: Optional[uuid.UUID] = None


class MyProfile(UserOut):
    tenant_name: str | None = None
    tenant_logo: str | None = None
    term: str = ""
    contact: str | None = None
    office_phone: str = ""
    address: str = ""
    study_minutes: int | None = None
    exam_divisor: int | None = None


class UserCreate(BaseModel):
    """Müdürün yeni kullanıcı eklerken göndereceği şema."""
    email: EmailStr
    password: str
    first_name: str
    last_name: str
    role: UserRole = UserRole.OGRENCI
    tc_no: Optional[str] = None
    phone: Optional[str] = None
    branch: Optional[str] = None        # Öğretmen için branş (Örn: "Matematik")
    grade_level: Optional[int] = None
    class_branch: Optional[str] = Field(default=None, max_length=20)
    classroom_id: Optional[uuid.UUID] = None


class UserRoleUpdate(BaseModel):
    """Müdürün kullanıcı rolünü güncellerken göndereceği şema."""
    role: UserRole
    branch: Optional[str] = None


class StudentParentLinkRequest(BaseModel):
    student_id: uuid.UUID
    parent_id: uuid.UUID


class FCMTokenUpdate(BaseModel):
    """Mobil uygulamadan gelen FCM Push Notification token şeması."""
    fcm_token: str


async def enrich_user_response(user: User, db: AsyncSession) -> dict:
    """Kullanıcı objesine rolüne göre profil bilgilerini (branch, grade_level vb.) ekler."""
    user_dict = {
        "id": user.id,
        "tenant_id": user.tenant_id,
        "first_name": user.first_name,
        "last_name": user.last_name,
        "email": user.email,
        "phone": user.phone,
        "role": user.role,
        "is_active": user.is_active,
        "branch": None,
        "grade_level": None,
    }

    if user.role == UserRole.OGRETMEN:
        result = await db.execute(
            select(TeacherProfile).where(
                TeacherProfile.user_id == user.id, TeacherProfile.tenant_id == user.tenant_id,
                TeacherProfile.is_deleted.is_(False),
            )
        )
        profile = result.scalar_one_or_none()
        if profile:
            user_dict["branch"] = profile.branch

    elif user.role == UserRole.OGRENCI:
        result = await db.execute(
            select(StudentProfile).where(
                StudentProfile.user_id == user.id, StudentProfile.tenant_id == user.tenant_id,
                StudentProfile.is_deleted.is_(False),
            )
        )
        profile = result.scalar_one_or_none()
        if profile:
            user_dict["class_branch"] = profile.class_branch
            user_dict["classroom_id"] = profile.classroom_id
            grade = (profile.class_branch or "").split("-")[0].strip()
            if grade.isdecimal():
                user_dict["grade_level"] = int(grade)

    return user_dict


@router.get("/", response_model=List[UserOut])
async def list_users(
    role: Optional[UserRole] = None,
    current_user: User = Depends(require_roles([UserRole.MUDUR, UserRole.OGRENCI_KOCU, UserRole.OGRETMEN, UserRole.REHBERLIKCI])),
    db: AsyncSession = Depends(get_db_session),
):
    """
    Kurumdaki aktif kullanıcıları listeler. İsteğe bağlı rol (role) ile filtreleme yapılabilir.
    """
    stmt = select(User).where(
        User.tenant_id == current_user.tenant_id,
        User.is_deleted == False
    )

    if current_user.role == UserRole.REHBERLIKCI:
        if role not in (None, UserRole.OGRENCI):
            raise HTTPException(403, "Yalnız öğrenci listesine erişebilirsiniz.")
        role = UserRole.OGRENCI
        stmt = stmt.where(User.is_active.is_(True))
    if role:
        stmt = stmt.where(User.role == role)

    result = await db.execute(stmt)
    users = result.scalars().all()

    response_list = []
    for u in users:
        enriched = await enrich_user_response(u, db)
        response_list.append(enriched)

    return response_list


@router.get("/students/export")
async def download_students(
    extension: Literal["csv", "xlsx"], template: bool = False,
    user: User = Depends(require_roles([UserRole.MUDUR])), db: AsyncSession = Depends(get_db_session),
):
    rows = [] if template else (await db.execute(select(
        User.first_name, User.last_name, User.email, StudentProfile.class_branch
    ).outerjoin(StudentProfile, (User.id == StudentProfile.user_id) &
                (User.tenant_id == StudentProfile.tenant_id) & StudentProfile.is_deleted.is_(False))
      .where(User.tenant_id == user.tenant_id, User.role == UserRole.OGRENCI,
             User.is_active.is_(True), User.is_deleted.is_(False))
      .order_by(User.last_name, User.first_name))).all()
    if not template:
        record(db, user, "GET", "/users/students/export")
    return await run_in_threadpool(export_students, rows, extension)


@router.post("/students/import", status_code=201)
async def upload_students(
    file: UploadFile, user: User = Depends(require_roles([UserRole.MUDUR])),
    db: AsyncSession = Depends(get_db_session),
):
    rows = await run_in_threadpool(parse_students, file.filename or "", await file.read(MAX_BYTES + 1))
    conflict = HTTPException(409, "E-posta kurumda zaten kayıtlı. Hiçbir öğrenci eklenmedi.")
    if await db.scalar(select(User.id).where(User.tenant_id == user.tenant_id, User.email.in_(rows.keys()))):
        raise conflict
    for email, (first, last, grade) in rows.items():
        student = User(tenant_id=user.tenant_id, first_name=first, last_name=last, email=email,
                       role=UserRole.OGRENCI, password_hash=await run_in_threadpool(get_password_hash, token_urlsafe(32)))
        student.student_profile = StudentProfile(tenant_id=user.tenant_id, class_branch=grade)
        db.add(student)
    try:
        await db.commit()
    except IntegrityError as exc:
        if exc.orig.sqlstate == "23505":
            raise conflict from exc
        raise
    return {"created": len(rows)}


@router.get("/me", response_model=MyProfile)
async def read_current_user(
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db_session)
):
    """Giriş yapan kullanıcının kendi bilgilerini branş ve seviye bilgisiyle birlikte döner."""
    enriched = await enrich_user_response(current_user, db)
    enriched["email_verified"] = current_user.email_verified
    if enriched.get("classroom_id"):
        enriched["classroom_name"] = await db.scalar(select(Classroom.name).where(
            Classroom.id == enriched["classroom_id"], Classroom.tenant_id == current_user.tenant_id,
            Classroom.is_deleted.is_(False)))
    tenant = await db.get(Tenant, current_user.tenant_id)
    if tenant and not tenant.is_deleted:
        identity = tenant.preferences.get("identity", {})
        rules = tenant.preferences.get("rules", {})
        enriched.update(tenant_name=tenant.name, tenant_logo=logo_key(tenant), term=identity.get("term", ""),
                        contact=identity.get("contact"), office_phone=identity.get("phone", ""),
                        address=identity.get("address", ""))
        if current_user.role != UserRole.VELI:
            enriched["study_minutes"] = rules.get("minutes", 45)
        if current_user.role not in (UserRole.VELI, UserRole.OGRENCI):
            enriched["exam_divisor"] = rules.get("divisor", 4)
    return enriched


class PrivacyChoice(BaseModel):
    accepted: bool
    version: str


@router.get("/me/privacy")
async def privacy(user: CurrentUser, db: AsyncSession = Depends(get_db_session)):
    tenant = await db.get(Tenant, user.tenant_id)
    policy = current_policy(tenant.preferences) or {
        "notice": NOTICE, "label": "v1.0", "effective": None, "retention": ""}
    version = NOTICE_VERSION if policy["label"] == "v1.0" else sha256(
        (policy["label"] + "\n" + policy["notice"]).encode()).hexdigest()
    last = await db.scalar(select(AuditLog).where(
        AuditLog.tenant_id == user.tenant_id, AuditLog.user_id == user.id,
        AuditLog.version == version, AuditLog.path == "/users/me/privacy",
    ).order_by(AuditLog.created_at.desc()).limit(1))
    return {**policy, "version": version, "accepted": bool(last and last.action == "ACCEPT"),
            "changed_at": last.created_at if last else None}


@router.post("/me/privacy")
async def set_privacy(choice: PrivacyChoice, user: CurrentUser, db: AsyncSession = Depends(get_db_session)):
    await db.scalar(select(Tenant.id).where(Tenant.id == user.tenant_id).with_for_update(read=True))
    await db.scalar(select(User.id).where(User.tenant_id == user.tenant_id, User.id == user.id).with_for_update())
    state = await privacy(user, db)
    if choice.version != state["version"]:
        raise HTTPException(409, "Bilgilendirme değişti. Sayfayı yenileyin.")
    if state["accepted"] != choice.accepted:
        record(db, user, "ACCEPT" if choice.accepted else "WITHDRAW", "/users/me/privacy", choice.version)
        await db.flush()
        return await privacy(user, db)
    return state


AUDIT_ACTIONS = {"GET": "İndirme", "POST": "Gönderme", "PUT": "Kaydetme", "PATCH": "Güncelleme",
                 "DELETE": "Kaldırma", "ACCEPT": "Okuma onayı", "WITHDRAW": "Onayı geri alma"}
AUDIT_ROLES = {"OGRENCI": "Öğrenci", "VELI": "Veli", "MUDUR": "Müdür",
               "OGRETMEN": "Öğretmen", "OGRENCI_KOCU": "Koç", "REHBERLIKCI": "Rehberlikçi"}


def audit_title(path):
    for key, title in (
        ("/auth/login", "Hesaba giriş"), ("reset-password", "Şifre yenileme"),
        ("students/export", "Öğrenci listesini indirme"), ("students/import", "Öğrenci listesi yükleme"),
        ("reactivate", "Hesabı yeniden açma"), ("manual-pay", "Taksit tahsilatı"),
        ("/cancel", "Etüt iptali"), ("/approve", "Etüt onayı"), ("/assign", "Etüt atama"),
        ("submissions", "Ödev teslimi"), ("/exams", "Deneme sınavı"), ("risks", "Başarı uyarısı"),
        ("privacy", "Aydınlatma metni"), ("role", "Kullanıcı rolü"), ("link-parent", "Veli bağlantısı"),
        ("/users/{user_id}", "Hesabı pasifleştirme"), ("users", "Kullanıcı"), ("attendance", "Yoklama"), ("study-sessions", "Etüt"),
        ("homeworks", "Ödev"), ("smtp-settings", "E-posta gönderimi"), ("test-email", "Test e-postası"),
        ("logo", "Kurum logosu"), ("tenants", "Kurum ayarları"), ("finance", "Finans"),
        ("guidance", "Rehberlik"), ("availability", "Müsaitlik"), ("holidays", "Tatil"),
        ("classrooms", "Derslik"), ("notifications", "Bildirim"), ("auth", "Hesap güvenliği"),
    ):
        if key in path:
            return title
    return "Kurum işlemi"


@router.get("/audit")
async def history(
    day: date | None = None, method: str = "", role: str = "", person: str = "", download: bool = False,
    user: User = Depends(require_roles([UserRole.MUDUR])),
    db: AsyncSession = Depends(get_db_session),
):
    actor = func.coalesce(AuditLog.actor_role, cast(User.role, String))
    query = select(
        AuditLog.action, AuditLog.path, AuditLog.created_at, AuditLog.version,
        User.first_name, User.last_name, actor.label("role"),
    ).join(User, (User.id == AuditLog.user_id) & (User.tenant_id == AuditLog.tenant_id)).where(
        AuditLog.tenant_id == user.tenant_id)
    if day:
        start = datetime.combine(day, time.min, APP_TZ)
        query = query.where(AuditLog.created_at >= start, AuditLog.created_at < start + timedelta(days=1))
    if method:
        query = query.where(AuditLog.action == method)
    if role:
        query = query.where(actor == role)
    if person.strip():
        query = query.where((User.first_name + " " + User.last_name).icontains(person.strip(), autoescape=True))
    rows = await db.execute(query.order_by(AuditLog.created_at.desc()).limit(100))
    result = [dict(r, label=audit_title(r.path), method=AUDIT_ACTIONS.get(r.action, "İşlem"),
                   role_name=AUDIT_ROLES.get(r.role, "Personel")) for r in rows.mappings()]
    if not download:
        return result
    output = StringIO()
    writer = csv.writer(output, delimiter=";", quoting=csv.QUOTE_ALL)
    writer.writerow(["Tarih", "Kullanıcı", "Rol", "İşlem", "Yöntem"])
    for row in result:
        name = f'{row["first_name"]} {row["last_name"]}'.strip()
        if name.startswith(("=", "+", "-", "@", "＝", "＋", "－", "＠")):
            name = "'" + name
        writer.writerow([row["created_at"].astimezone(APP_TZ).strftime("%d.%m.%Y %H:%M"),
                         name, row["role_name"], row["label"], row["method"]])
    return Response(output.getvalue().encode("utf-8-sig"), media_type="text/csv",
                    headers={"Content-Disposition": "attachment; filename=islemler.csv"})


@router.patch("/me/fcm-token")
async def update_fcm_token(
    payload: FCMTokenUpdate,
    current_user: CurrentUser,
    db: AsyncSession = Depends(get_db_session)
):
    """
    Giriş yapan kullanıcının cihazına ait FCM token'ını kaydeder/günceller.
    Mobil uygulama her açıldığında bu endpoint'e token göndermelidir.
    """
    current_user.fcm_token = payload.fcm_token
    db.add(current_user)
    await db.commit()

    return {"message": "FCM Token başarıyla güncellendi.", "fcm_token": payload.fcm_token}


@router.post("/", response_model=UserOut, status_code=status.HTTP_201_CREATED)
async def create_user(
    user_in: UserCreate,
    current_user: User = Depends(require_roles([UserRole.MUDUR])),
    db: AsyncSession = Depends(get_db_session),
):
    """
    Sadece MÜDÜR yetkisine sahip kullanıcılar yeni kullanıcı ekleyebilir.
    Öğretmenler için branş, öğrenciler için profil kaydını otomatik yapar.
    """
    # 1) E-posta benzersizlik kontrolü
    existing_user_query = await db.execute(
        select(User).where(User.tenant_id == current_user.tenant_id, User.email == user_in.email)
    )
    if existing_user_query.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Bu e-posta adresine sahip bir kullanıcı zaten mevcut.",
        )

    if user_in.classroom_id and not await db.scalar(select(Classroom.id).where(
        Classroom.tenant_id == current_user.tenant_id, Classroom.id == user_in.classroom_id,
        Classroom.is_deleted.is_(False),
    )):
        raise HTTPException(404, "Derslik bulunamadı.")

    # 2) Şifreyi hash'le
    hashed_password = get_password_hash(user_in.password)

    # 3) Kullanıcıyı oluştur
    new_user = User(
        tenant_id=current_user.tenant_id,
        email=user_in.email,
        password_hash=hashed_password,
        first_name=user_in.first_name,
        last_name=user_in.last_name,
        role=user_in.role,
        tc_no=user_in.tc_no,
        phone=user_in.phone,
        is_active=True,
    )

    db.add(new_user)
    await db.flush()  # ID alabilmek için

    # 4) Rol bazlı profil kayıtları
    if new_user.role == UserRole.OGRENCI:
        student_profile = StudentProfile(
            tenant_id=current_user.tenant_id,
            user_id=new_user.id,
            classroom_id=user_in.classroom_id,
            class_branch=(user_in.class_branch or "").strip() or (str(user_in.grade_level) if user_in.grade_level else None),
        )
        db.add(student_profile)

    elif new_user.role == UserRole.OGRETMEN:
        teacher_profile = TeacherProfile(
            tenant_id=current_user.tenant_id,
            user_id=new_user.id,
            branch=user_in.branch or "Genel",  # Belirtilmediyse varsayılan branş
        )
        db.add(teacher_profile)

    await db.commit()
    await db.refresh(new_user)

    # 5) Yanıtı branş ve seviye bilgisiyle zenginleştirerek dön
    enriched = await enrich_user_response(new_user, db)
    return enriched


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def deactivate_student(
    user_id: uuid.UUID,
    current_user: User = Depends(require_roles([UserRole.MUDUR])),
    db: AsyncSession = Depends(get_db_session),
):
    if user_id == current_user.id:
        raise HTTPException(409, "Kendi hesabınızı pasifleştiremezsiniz.")
    await set_student_active(db, current_user.tenant_id, user_id, False)


@router.patch("/{user_id}/reactivate", status_code=status.HTTP_204_NO_CONTENT)
async def reactivate_student(
    user_id: uuid.UUID,
    current_user: User = Depends(require_roles([UserRole.MUDUR])),
    db: AsyncSession = Depends(get_db_session),
):
    await set_student_active(db, current_user.tenant_id, user_id, True)


async def set_student_active(db: AsyncSession, tenant_id: uuid.UUID, user_id: uuid.UUID, active: bool):
    student = await db.scalar(select(User).where(
        User.id == user_id, User.tenant_id == tenant_id, User.is_deleted.is_(False),
    ).with_for_update())
    if student is None:
        raise HTTPException(404, "Öğrenci bulunamadı.")
    if student.role != UserRole.OGRENCI:
        raise HTTPException(409, "Yalnızca öğrenci hesaplarının durumu değiştirilebilir.")
    if student.is_active != active:
        student.is_active = active
        student.session_version += 1
        if not active:
            student.fcm_token = None
        await db.commit()


@router.patch("/{user_id}/role", response_model=UserOut)
async def update_user_role(
    user_id: uuid.UUID,
    payload: UserRoleUpdate,
    current_user: User = Depends(require_roles([UserRole.MUDUR])),
    db: AsyncSession = Depends(get_db_session),
):
    """
    Sadece MÜDÜR yetkisine sahip kullanıcılar kurumdaki bir kullanıcının rolünü güncelleyebilir.
    """
    result = await db.execute(
        select(User).where(
            User.id == user_id,
            User.tenant_id == current_user.tenant_id,
            User.is_deleted == False,
        )
    )
    target_user = result.scalar_one_or_none()
    if not target_user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Kullanıcı bulunamadı.",
        )

    target_user.role = payload.role
    db.add(target_user)

    if payload.role == UserRole.OGRETMEN:
        profile_res = await db.execute(
            select(TeacherProfile).where(
                TeacherProfile.user_id == target_user.id,
                TeacherProfile.tenant_id == current_user.tenant_id,
            )
        )
        teacher_profile = profile_res.scalar_one_or_none()
        if not teacher_profile:
            teacher_profile = TeacherProfile(
                tenant_id=current_user.tenant_id,
                user_id=target_user.id,
                branch=payload.branch or "Genel",
            )
            db.add(teacher_profile)
        elif payload.branch:
            teacher_profile.branch = payload.branch
            db.add(teacher_profile)

    await db.commit()
    await db.refresh(target_user)

    return await enrich_user_response(target_user, db)


@router.post("/link-parent", status_code=status.HTTP_201_CREATED)
async def link_parent_to_student(
    request: StudentParentLinkRequest,
    current_user: User = Depends(require_roles([UserRole.MUDUR, UserRole.REHBERLIKCI])),
    db: AsyncSession = Depends(get_db_session),
):
    student = await db.scalar(select(User).where(
        User.id == request.student_id, User.tenant_id == current_user.tenant_id,
        User.is_active.is_(True), User.is_deleted.is_(False),
    ))
    if not student or student.role != UserRole.OGRENCI:
        raise HTTPException(status_code=404, detail="Geçerli bir öğrenci bulunamadı.")

    parent = await db.scalar(select(User).where(
        User.id == request.parent_id, User.tenant_id == current_user.tenant_id,
        User.is_active.is_(True), User.is_deleted.is_(False),
    ))
    if not parent or parent.role != UserRole.VELI:
        raise HTTPException(status_code=404, detail="Geçerli bir veli bulunamadı.")

    query = select(StudentParent).where(
        StudentParent.tenant_id == current_user.tenant_id,
        StudentParent.student_id == request.student_id,
        StudentParent.parent_id == request.parent_id
    )
    link = await db.scalar(query.with_for_update())
    if link:
        if not link.is_deleted:
            raise HTTPException(400, "Bu veli zaten bu öğrenciye bağlı.")
        link.is_deleted = False
        link.deleted_at = None
    else:
        db.add(StudentParent(
            tenant_id=current_user.tenant_id, student_id=student.id, parent_id=parent.id,
        ))
    await db.commit()

    return {"message": "Veli, öğrenciye başarıyla bağlandı."}
