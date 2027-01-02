"""
Kullanıcı Endpoint'leri (`app/routers/users.py`)
================================================================
"""

from __future__ import annotations

import csv
import uuid
from datetime import date, datetime, time, timedelta, timezone
from io import StringIO
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, Form, HTTPException, Request, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, EmailStr, Field, ValidationError, model_validator
from sqlalchemy import String, cast, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.audit import AuditLog, NOTICE, notice_version, record
from ..core.config import APP_TZ
from ..schemas.institution import current_policy
from ..schemas.staff_scope import ScopeInput, ScopeOut, ScopeSummary
from ..schemas.student_import import NUMBER, ImportApproval, ImportPreview, ImportResult, StudentNumber
from ..schemas.responses import CSV, Message, Timestamp, XLSX, download as file_docs, errors
from ..services import deliveries, enrolment, erasure, guardians, second_step, security_events, staff_scope, student_import, terms
from ..services.account_grants import close_sessions, issue
from ..services.institution import logo_key
from ..services.notification_service import create_notification
from ..services.security_events import note
from ..database import SESSION
from ..dependencies import CurrentUser, require_roles
from ..models.classroom import Classroom
from ..models import NotificationType, Tenant, User, UserRole, StudentParent, StudentProfile, TeacherProfile
from ..security import get_password_hash
from ..services.student_files import COLUMNS, LIST, MAX_BYTES, export_students
from ..services.uploads import receive
from ..services.user_directory import enrich_user_response, list_directory

router = APIRouter(prefix="/users", tags=["users"], responses=errors(401, 403))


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
    student_number: str | None = None
    standing: str | None = None         # Hesabı kapalı öğrenci: graduated, left veya paused.
    erased: bool = False  # Verileri silindi. Adı yalnız yasal süresi dolmayan sözleşmesi için duruyor.
    classroom_id: Optional[uuid.UUID] = None
    second_step: bool | None = None     # Yalnız müdürün listesinde dolu gelir.
    scope: ScopeSummary | None = None   # Yalnız müdürün listesinde, öğretmen, rehberlik ve koç için dolu gelir.


class MyProfile(UserOut):
    second_step_missing: bool = False   # Kurum istiyor, hesapta henüz kurulmamış.
    tenant_name: str | None = None
    tenant_logo: str | None = None
    term: str = ""
    contact: str | None = None
    office_phone: str = ""
    address: str = ""
    support: str = ""                   # Uygulama açılmadığında aranacak kişi. Yalnız personel görür.
    support_phone: str = ""
    study_minutes: int | None = None
    exam_divisor: int | None = None
    notice_unread: bool = False         # Yürürlükteki aydınlatma metnini henüz okumadı.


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
    student_number: str | None = Field(None, max_length=20, pattern=NUMBER)
    classroom_id: Optional[uuid.UUID] = None


class UserRoleUpdate(BaseModel):
    """Müdürün kullanıcı rolünü güncellerken göndereceği şema."""
    role: UserRole
    branch: Optional[str] = None


class ParentRights(BaseModel):
    relation: Literal["anne", "baba", "vasi", "diger"] | None = None
    guardian: bool = True
    payer: bool | None = None  # Only the manager decides who sees money. Empty keeps it, a new link gets it from the manager.
    confirmed: bool = False  # The person's identity and bond with the student were checked. A new link needs it.

    @model_validator(mode="after")
    def opens_something(self):
        if not self.guardian and not self.payer:
            raise ValueError("En az bir yetki seçin. Hiçbirini görmeyecekse bağı kaldırın.")
        return self


class StudentParentLinkRequest(ParentRights):
    student_id: uuid.UUID
    parent_id: uuid.UUID


class LinkedParent(BaseModel):
    id: uuid.UUID
    name: str
    email: str
    phone: str | None
    is_active: bool
    relation: str | None
    guardian: bool
    payer: bool
    verified_at: Timestamp | None
    verified_by: str | None


class Outreach(BaseModel):
    """What the contact person agreed to before the registration. About offers only, not about the lessons."""
    call: bool
    message: bool
    email: bool
    how: str
    at: Timestamp


class StudentContacts(BaseModel):
    student_number: str | None
    parents: list[LinkedParent]
    outreach: Outreach | None = None
    emergency_name: str | None
    emergency_phone: str | None


class EmergencyContact(BaseModel):
    """İkisi de boşsa kayıt silinir."""
    name: str | None = Field(None, max_length=120)
    phone: str | None = Field(None, max_length=25, pattern=r"^\+?[0-9][0-9 ()-]{6,}$")

    @model_validator(mode="after")
    def complete(self):
        self.name = self.name and " ".join(self.name.split()) or None
        if bool(self.name) != bool(self.phone):
            raise ValueError("Acil durum kişisinin adını ve telefonunu birlikte yazın.")
        return self


class FCMTokenUpdate(BaseModel):
    """Mobil uygulamadan gelen FCM Push Notification token şeması."""
    fcm_token: str


class FCMTokenSaved(Message):
    fcm_token: str


@router.get("/", response_model=List[UserOut])
async def list_users(
    role: Optional[UserRole] = None,
    current_user: User = Depends(require_roles([UserRole.MUDUR, UserRole.OGRENCI_KOCU, UserRole.OGRETMEN, UserRole.REHBERLIKCI])),
    db: AsyncSession = SESSION,
):
    """
    Müdür kurumdaki kullanıcıları, diğer personel yalnız sorumlu olduğu öğrencileri listeler.
    """
    return await list_directory(db, current_user, role)


@router.get("/students/export", response_class=Response, responses=file_docs(CSV, XLSX))
async def download_students(
    extension: Literal["csv", "xlsx"], template: bool = False,
    user: User = Depends(require_roles([UserRole.MUDUR])), db: AsyncSession = SESSION,
):
    rows = [] if template else (await db.execute(select(
        User.first_name, User.last_name, User.email, StudentProfile.class_branch, StudentProfile.student_number
    ).outerjoin(StudentProfile, (User.id == StudentProfile.user_id) &
                (User.tenant_id == StudentProfile.tenant_id) & StudentProfile.is_deleted.is_(False))
      .where(User.tenant_id == user.tenant_id, User.role == UserRole.OGRENCI,
             User.is_active.is_(True), User.is_deleted.is_(False))
      .order_by(User.last_name, User.first_name))).all()
    if not template:
        record(db, user, "GET", "/users/students/export")
        note(db, user, "students_downloaded")
    return await run_in_threadpool(export_students, rows, extension, tuple(COLUMNS.values()) if template else LIST)


@router.post("/students/import/preview", response_model=ImportPreview, responses=errors(400, 413, 415, 422, 429, 503))
async def preview_students(file: UploadFile, user: User = Depends(require_roles([UserRole.MUDUR])), db: AsyncSession = SESSION):
    """Say what would happen to every row of the file. Nothing is stored."""
    data, _ = await receive(db, user, file, MAX_BYTES)
    return await student_import.preview(db, user, file.filename or "", data)


@router.post("/students/import", response_model=ImportResult, status_code=201,
             responses=errors(400, 409, 413, 415, 422, 429, 503))
async def upload_students(
    file: UploadFile, payload: str | None = Form(None), user: User = Depends(require_roles([UserRole.MUDUR])),
    db: AsyncSession = SESSION,
):
    """Without a payload every row has to be new, otherwise nothing is added."""
    try:
        approval = ImportApproval.model_validate_json(payload) if payload else None
    except ValidationError:
        raise HTTPException(422, "Eklenecek satırları kontrol edin.") from None
    data, _ = await receive(db, user, file, MAX_BYTES)
    return await student_import.save(db, user, file.filename or "", data, approval)


@router.get("/me", response_model=MyProfile)
async def read_current_user(
    request: Request,
    current_user: CurrentUser,
    db: AsyncSession = SESSION
):
    """Giriş yapan kullanıcının kendi bilgilerini branş ve seviye bilgisiyle birlikte döner."""
    enriched = await enrich_user_response(current_user, db)
    enriched["email_verified"] = current_user.email_verified
    enriched["second_step_missing"] = request.state.second_step_missing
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
            enriched.update(exam_divisor=rules.get("divisor", 4), support=identity.get("support", ""),
                            support_phone=identity.get("support_phone", ""))
        enriched["notice_unread"] = not (await privacy(current_user, db))["accepted"]
    return enriched


class PrivacyChoice(BaseModel):
    accepted: Literal[True] = True
    version: str


class PrivacyState(BaseModel):
    """The notice in force and whether the user has read exactly this version.

    Reading is not consent, so it is never asked for and cannot be taken back. Consent is in routers/consents.py.
    """
    notice: str
    label: str
    effective: date | None
    retention: str
    version: str
    accepted: bool
    changed_at: Timestamp | None


@router.get("/me/privacy", response_model=PrivacyState)
async def privacy(user: CurrentUser, db: AsyncSession = SESSION):
    tenant = await db.get(Tenant, user.tenant_id)
    policy = current_policy(tenant.preferences) or {
        "notice": NOTICE, "label": "v1.0", "effective": None, "retention": ""}
    version = notice_version(policy["label"], policy["notice"])
    last = await db.scalar(select(AuditLog).where(
        AuditLog.tenant_id == user.tenant_id, AuditLog.user_id == user.id,
        AuditLog.version == version, AuditLog.path == "/users/me/privacy",
    ).order_by(AuditLog.created_at.desc()).limit(1))
    return {**policy, "version": version, "accepted": bool(last and last.action == "ACCEPT"),
            "changed_at": last.created_at if last else None}


@router.post("/me/privacy", response_model=PrivacyState, responses=errors(409))
async def set_privacy(choice: PrivacyChoice, user: CurrentUser, db: AsyncSession = SESSION):
    await db.scalar(select(Tenant.id).where(Tenant.id == user.tenant_id).with_for_update(read=True))
    await db.scalar(select(User.id).where(User.tenant_id == user.tenant_id, User.id == user.id).with_for_update())
    state = await privacy(user, db)
    if choice.version != state["version"]:
        raise HTTPException(409, "Bilgilendirme değişti. Sayfayı yenileyin.")
    if not state["accepted"]:
        record(db, user, "ACCEPT", "/users/me/privacy", choice.version)
        await db.flush()
        return await privacy(user, db)
    return state


AUDIT_ACTIONS = {"GET": "İndirme", "POST": "Gönderme", "PUT": "Kaydetme", "PATCH": "Güncelleme",
                 "DELETE": "Kaldırma", "ACCEPT": "Metni okuma", "WITHDRAW": "Okuma kaydını geri alma",
                 "CONSENT": "İzin verme", "REFUSE": "İzin vermeme"}
AUDIT_ROLES = {"OGRENCI": "Öğrenci", "VELI": "Veli", "MUDUR": "Müdür",
               "OGRETMEN": "Öğretmen", "OGRENCI_KOCU": "Koç", "REHBERLIKCI": "Rehberlikçi"}
PARENT_RIGHTS = {"guardian": "ders ve notlar", "payer": "taksitler"}


def audit_title(path):
    for key, title in (
        ("/auth/login", "Hesaba giriş"), ("login-code", "Giriş kodu verme"), ("/sessions", "Cihaz oturumunu kapatma"),
        ("second-step", "İki adımlı doğrulama"), ("/scope", "Personel sorumluluğu"), ("reset-password", "Şifre yenileme"),
        ("students/export", "Öğrenci listesini indirme"), ("students/import", "Öğrenci listesi yükleme"),
        ("reactivate", "Hesabı yeniden açma"), ("manual-pay", "Taksit tahsilatı"), ("take-back", "Tahsilatı geri alma"), ("/cash", "Gün sonu kasa sayımı"),
        ("teacher-notes", "Öğretmen notu"), ("my-exams", "Kişisel deneme"), ("/exams/layouts", "Deneme dosyası düzeni"), ("/exams/uploads", "Deneme yüklemesini geri alma"), ("/exams/bulk", "Toplu deneme belgesi"),
        ("/calls", "Veli araması"), ("/cancel", "Etüt iptali"), ("/approve", "Etüt onayı"), ("/assign", "Etüt atama"), ("/move", "Etüt saati değişikliği"),
        ("/exams/preview", "Deneme belgesi önizleme"), ("/exams/plans/", "Konu çalışmasını kapatma"), ("/exams/{student_id}/plan", "Konu çalışması onayı"),
        ("submissions", "Ödev teslimi"), ("/exams", "Deneme sınavı"), ("risks", "Başarı uyarısı"),
        ("privacy", "Aydınlatma metni"), ("/consents", "Açık rıza"), ("/data-requests", "Kişisel veri başvurusu"),
        ("students/term", "Dönem değişikliği"), ("/papers", "Öğrenci belgesi"), ("/enrolments", "Kayıt ve ayrılma dosyası"), ("/candidates", "Aday öğrenci"), ("role", "Kullanıcı rolü"), ("link-parent", "Veli bağlantısı"), ("/parents", "Veli bağlantısı"),
        ("emergency-contact", "Acil durum kişisi"), ("student-number", "Öğrenci numarası"),
        ("/users/{user_id}", "Hesabı pasifleştirme"), ("users", "Kullanıcı"), ("attendance", "Yoklama"), ("study-sessions/waiting", "Etüt sırası"), ("study-sessions", "Etüt"),
        ("homeworks", "Ödev"), ("smtp-settings", "E-posta gönderimi"), ("test-email", "Test e-postası"),
        ("logo", "Kurum logosu"), ("tenants", "Kurum ayarları"), ("finance", "Finans"),
        ("guidance", "Rehberlik"), ("availability", "Müsaitlik"), ("holidays", "Tatil"), ("/days/", "Tek günlük ders değişikliği"), ("class-schedules/draft", "Yeni program taslağı"), ("class-schedules", "Ders programı"),
        ("classrooms", "Derslik"), ("notifications", "Bildirim"), ("auth", "Hesap güvenliği"),
    ):
        if key in path:
            return title
    return "Kurum işlemi"


class AuditEntry(BaseModel):
    action: str
    path: str
    created_at: Timestamp
    version: str | None
    first_name: str
    last_name: str
    role: str
    label: str
    method: str
    role_name: str


# JSON by default, a CSV file with download=true.
@router.get("/audit", response_model=list[AuditEntry], responses=file_docs(CSV))
async def history(
    day: date | None = None, method: str = "", role: str = "", person: str = "", download: bool = False,
    user: User = Depends(require_roles([UserRole.MUDUR])),
    db: AsyncSession = SESSION,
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
    note(db, user, "history_downloaded")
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


class SecurityEventOut(BaseModel):
    id: uuid.UUID
    created_at: Timestamp
    title: str
    alarm: bool
    actor: str | None
    subject_id: uuid.UUID | None
    subject: str | None
    related: str | None
    detail: str | None


@router.get("/security-events", response_model=list[SecurityEventOut])
async def security_history(
    group: Literal["signin", "authority", "data", "access"] | None = None, alarms: bool = False, day: date | None = None,
    user: User = Depends(require_roles([UserRole.MUDUR])),
    db: AsyncSession = SESSION,
):
    """The latest 100 events: failed sign-ins, changes of authority, downloads and refused access."""
    def name(person):
        return person and f"{person.first_name} {person.last_name}".strip()

    def explain(event):
        if event.kind == "access_refused":
            return audit_title(event.detail)
        if event.kind.startswith("parent_"):
            return event.detail and "Görür: " + ", ".join(PARENT_RIGHTS[right] for right in event.detail.split(","))
        if event.kind == erasure.EVENT and event.subject_id is None:
            return "Aday öğrenci kaydı"
        if event.kind == erasure.EVENT:
            return erasure.describe(event.detail.split(","))
        return event.detail and " → ".join(AUDIT_ROLES[role] for role in event.detail.split(">"))

    return [SecurityEventOut(
        id=event.id, created_at=event.created_at, title=security_events.TITLES[event.kind],
        alarm=event.kind in security_events.ALARMS, actor=name(actor), subject_id=event.subject_id, subject=name(subject),
        related=name(related), detail=explain(event),
    ) for event, actor, subject, related in await security_events.history(db, user.tenant_id, group, alarms, day)]


@router.patch("/me/fcm-token", response_model=FCMTokenSaved, responses=errors(409))
async def update_fcm_token(
    payload: FCMTokenUpdate,
    current_user: CurrentUser,
    db: AsyncSession = SESSION
):
    """
    Giriş yapan kullanıcının cihazına ait FCM token'ını kaydeder/günceller.
    Mobil uygulama her açıldığında bu endpoint'e token göndermelidir.
    """
    await deliveries.need_push(db, current_user.tenant_id)
    current_user.fcm_token = payload.fcm_token
    db.add(current_user)
    await db.commit()

    return {"message": "FCM Token başarıyla güncellendi.", "fcm_token": payload.fcm_token}


@router.post("/", response_model=UserOut, status_code=status.HTTP_201_CREATED, responses=errors(400, 404, 409))
async def create_user(
    user_in: UserCreate,
    current_user: User = Depends(require_roles([UserRole.MUDUR])),
    db: AsyncSession = SESSION,
):
    """
    Sadece MÜDÜR yetkisine sahip kullanıcılar yeni kullanıcı ekleyebilir.
    Öğretmenler için branş, öğrenciler için profil kaydını otomatik yapar.
    """
    # 1) E-posta benzersizlik kontrolü. Giriş küçük harfle arar, büyük harfli kayıtla giriş yapılamaz.
    email = user_in.email.lower()
    existing_user_query = await db.execute(
        select(User).where(User.tenant_id == current_user.tenant_id, User.email == email)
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

    if user_in.student_number and await db.scalar(select(StudentProfile.user_id).where(
        StudentProfile.tenant_id == current_user.tenant_id, StudentProfile.student_number == user_in.student_number)):
        raise HTTPException(409, "Bu öğrenci numarası başka bir öğrencide kayıtlı.")

    # 2) Şifreyi hash'le
    hashed_password = get_password_hash(user_in.password)

    # 3) Kullanıcıyı oluştur
    new_user = User(
        tenant_id=current_user.tenant_id,
        email=email,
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
            student_number=user_in.student_number,
        )
        db.add(student_profile)
        await enrolment.joined(db, current_user, new_user.id)

    elif new_user.role == UserRole.OGRETMEN:
        teacher_profile = TeacherProfile(
            tenant_id=current_user.tenant_id,
            user_id=new_user.id,
            branch=user_in.branch or "Genel",  # Belirtilmediyse varsayılan branş
        )
        db.add(teacher_profile)

    if new_user.role not in (UserRole.OGRENCI, UserRole.VELI):
        note(db, current_user, "staff_added", new_user.id, detail=new_user.role.value)
    await db.commit()
    await db.refresh(new_user)

    # 5) Yanıtı branş ve seviye bilgisiyle zenginleştirerek dön
    enriched = await enrich_user_response(new_user, db)
    return enriched


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT, responses=errors(404, 409))
async def deactivate_student(
    user_id: uuid.UUID,
    current_user: User = Depends(require_roles([UserRole.MUDUR])),
    db: AsyncSession = SESSION,
):
    if user_id == current_user.id:
        raise HTTPException(409, "Kendi hesabınızı pasifleştiremezsiniz.")
    await set_student_active(db, current_user, user_id, False)


@router.patch("/{user_id}/reactivate", status_code=status.HTTP_204_NO_CONTENT, responses=errors(404, 409))
async def reactivate_student(
    user_id: uuid.UUID,
    current_user: User = Depends(require_roles([UserRole.MUDUR])),
    db: AsyncSession = SESSION,
):
    await set_student_active(db, current_user, user_id, True)


@router.delete("/{user_id}/second-step", status_code=status.HTTP_204_NO_CONTENT, responses=errors(404, 409))
async def reset_second_step(
    user_id: uuid.UUID,
    current_user: User = Depends(require_roles([UserRole.MUDUR])),
    db: AsyncSession = SESSION,
):
    """For a colleague who lost both the phone and the recovery codes. The password still protects the account."""
    if user_id == current_user.id:
        raise HTTPException(409, "Kendi doğrulamanızı Profilim sayfasından yönetin.")
    person = await db.scalar(select(User).where(
        User.id == user_id, User.tenant_id == current_user.tenant_id, User.is_deleted.is_(False)).with_for_update())
    factor = person and await second_step.factor_of(db, person)
    if not factor or not factor.confirmed_at:
        raise HTTPException(404, "Bu kişinin hesabında iki adımlı doğrulama açık değil.")
    await db.delete(factor)
    person.session_version += 1
    await close_sessions(db, person)
    note(db, current_user, "second_step_removed", person.id)


class LoginCode(BaseModel):
    code: str
    expires_at: Timestamp


@router.post("/{user_id}/login-code", response_model=LoginCode, status_code=status.HTTP_201_CREATED, responses=errors(404, 409))
async def give_login_code(
    user_id: uuid.UUID,
    response: Response,
    current_user: User = Depends(require_roles([UserRole.MUDUR])),
    db: AsyncSession = SESSION,
):
    """For someone who gets no e-mail. The manager hands the code over, and the person chooses a password with it."""
    if user_id == current_user.id:
        raise HTTPException(409, "Kendi şifrenizi giriş sayfasındaki “Şifremi unuttum” ile yenileyin.")
    person = await db.scalar(select(User).where(
        User.id == user_id, User.tenant_id == current_user.tenant_id, User.is_deleted.is_(False)).with_for_update())
    if person is None:
        raise HTTPException(404, "Kullanıcı bulunamadı.")
    if not person.is_active:
        raise HTTPException(409, "Hesap kapalı. Önce hesabı etkinleştirin.")
    expires = datetime.now(timezone.utc) + timedelta(hours=24)
    code = await issue(db, person, "reset", deadline=expires)
    note(db, current_user, "login_code_given", person.id)
    await create_notification(db, person.tenant_id, person.id, "Giriş kodu verildi",
                              "Kurum müdürü hesabınız için giriş kodu oluşturdu. Kodu siz istemediyseniz müdürünüzle görüşün.",
                              NotificationType.SYSTEM, reference_type="security")
    response.headers["Cache-Control"] = "no-store"
    return {"code": code, "expires_at": expires}


@router.delete("/{user_id}/sessions", status_code=status.HTTP_204_NO_CONTENT, responses=errors(404, 409))
async def close_sessions_of(
    user_id: uuid.UUID,
    current_user: User = Depends(require_roles([UserRole.MUDUR])),
    db: AsyncSession = SESSION,
):
    """Stops someone who got into another person's account. The password stays, so its owner must renew it."""
    if user_id == current_user.id:
        raise HTTPException(409, "Kendi cihazlarınızı Profilim sayfasından yönetin.")
    person = await db.scalar(select(User).where(
        User.id == user_id, User.tenant_id == current_user.tenant_id, User.is_deleted.is_(False)).with_for_update())
    if person is None:
        raise HTTPException(404, "Kullanıcı bulunamadı.")
    person.session_version += 1
    await close_sessions(db, person)
    note(db, current_user, "sessions_closed", person.id)


@router.get("/{user_id}/scope", response_model=ScopeOut, responses=errors(404, 409))
async def get_scope(
    user_id: uuid.UUID,
    current_user: User = Depends(require_roles([UserRole.MUDUR])),
    db: AsyncSession = SESSION,
):
    """Personelin sorumlu olduğu sınıf ve öğrenciler."""
    return await staff_scope.read(db, current_user.tenant_id, user_id)


@router.put("/{user_id}/scope", response_model=ScopeOut, responses=errors(404, 409))
async def save_scope(
    user_id: uuid.UUID, data: ScopeInput,
    current_user: User = Depends(require_roles([UserRole.MUDUR])),
    db: AsyncSession = SESSION,
):
    note(db, current_user, "scope_changed", user_id)
    return await staff_scope.replace(db, current_user.tenant_id, user_id, data)


async def set_student_active(db: AsyncSession, manager: User, user_id: uuid.UUID, active: bool):
    student = await db.scalar(select(User).where(
        User.id == user_id, User.tenant_id == manager.tenant_id, User.is_deleted.is_(False),
    ).with_for_update())
    if student is None:
        raise HTTPException(404, "Öğrenci bulunamadı.")
    if student.role != UserRole.OGRENCI:
        raise HTTPException(409, "Yalnızca öğrenci hesaplarının durumu değiştirilebilir.")
    if student.erased_at:
        raise HTTPException(409, "Bu kişinin verileri silindi. Yeniden kayıt için yeni hesap açın.")
    if student.is_active != active:
        await (terms.reopen(db, manager, student) if active else terms.close(db, manager, student, "left"))
        await db.commit()


@router.patch("/{user_id}/role", response_model=UserOut, responses=errors(404))
async def update_user_role(
    user_id: uuid.UUID,
    payload: UserRoleUpdate,
    current_user: User = Depends(require_roles([UserRole.MUDUR])),
    db: AsyncSession = SESSION,
):
    """
    Sadece MÜDÜR yetkisine sahip kullanıcılar kurumdaki bir kullanıcının rolünü güncelleyebilir.
    """
    result = await db.execute(
        select(User).where(
            User.id == user_id,
            User.tenant_id == current_user.tenant_id,
            User.is_deleted == False,
        ).with_for_update()
    )
    target_user = result.scalar_one_or_none()
    if not target_user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Kullanıcı bulunamadı.",
        )

    if target_user.role != payload.role:
        # Eski görevin sorumluluğu yeni role taşınmaz. Müdür yeniden belirler.
        await staff_scope.clear(db, current_user.tenant_id, user_id)
        note(db, current_user, "role_changed", user_id, detail=f"{target_user.role.value}>{payload.role.value}")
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


@router.post("/link-parent", response_model=Message, status_code=status.HTTP_201_CREATED, responses=errors(400, 404))
async def link_parent_to_student(
    request: StudentParentLinkRequest,
    current_user: User = Depends(require_roles([UserRole.MUDUR, UserRole.REHBERLIKCI])),
    db: AsyncSession = SESSION,
):
    await staff_scope.require_students(db, current_user, [request.student_id])
    if not request.confirmed:
        raise HTTPException(400, "Önce kişinin kimliğini ve öğrenciyle bağını kontrol ettiğinizi onaylayın.")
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
        link.is_deleted, link.deleted_at = False, None
    else:
        link = StudentParent(tenant_id=current_user.tenant_id, student_id=student.id, parent_id=parent.id)
        db.add(link)
    link.payer = current_user.role == UserRole.MUDUR
    guardians.apply(link, current_user, request)
    note(db, current_user, "parent_linked", parent.id, related=student.id, detail=guardians.summary(link))
    await db.commit()

    return {"message": "Veli, öğrenciye başarıyla bağlandı."}


linkers = require_roles([UserRole.MUDUR, UserRole.REHBERLIKCI])


@router.get("/{user_id}/parents", response_model=StudentContacts, responses=errors(404))
async def student_contacts(user_id: uuid.UUID, user: User = Depends(linkers), db: AsyncSession = SESSION):
    """Öğrencinin velileri, neyi görebildikleri, bağı kimin kontrol ettiği ve acil durum kişisi."""
    return await guardians.contacts(db, user, user_id)


@router.patch("/{user_id}/parents/{parent_id}", status_code=204, responses=errors(404))
async def change_parent(user_id: uuid.UUID, parent_id: uuid.UUID, data: ParentRights, user: User = Depends(linkers),
                        db: AsyncSession = SESSION):
    await guardians.change(db, user, user_id, parent_id, data)


@router.delete("/{user_id}/parents/{parent_id}", status_code=204, responses=errors(404))
async def end_parent(user_id: uuid.UUID, parent_id: uuid.UUID, user: User = Depends(linkers), db: AsyncSession = SESSION):
    """Veli, açık oturumu olsa bile sonraki isteğinde bu öğrenciye ait hiçbir kaydı ve eski bildirimi göremez."""
    await guardians.end(db, user, user_id, parent_id)


@router.put("/{user_id}/emergency-contact", status_code=204, responses=errors(404))
async def emergency_contact(user_id: uuid.UUID, data: EmergencyContact, user: User = Depends(linkers), db: AsyncSession = SESSION):
    await guardians.set_emergency(db, user, user_id, data)


@router.put("/{user_id}/student-number", status_code=204, responses=errors(404, 409))
async def student_number(user_id: uuid.UUID, data: StudentNumber, user: User = Depends(require_roles([UserRole.MUDUR])),
                         db: AsyncSession = SESSION):
    await guardians.set_number(db, user, user_id, data.number)
