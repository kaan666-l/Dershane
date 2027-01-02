from datetime import datetime, timedelta, timezone
from hashlib import sha256
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import JSONResponse
from limits import RateLimitItemPerMinute
from pydantic import BaseModel, EmailStr, Field, SecretStr
from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.background import BackgroundTask

from backend.app.core.audit import record
from backend.app.core.config import settings
from backend.app.core.jwt import create_access_token
from backend.app.core.throttle import hit, per_minute
from backend.app.database import bind_tenant, SESSION
from backend.app.dependencies import CurrentUser, require_roles
from backend.app.models import Tenant, User, UserRole
from backend.app.schemas import Token, UserLogin, UserRegister
from backend.app.schemas.responses import Message, Timestamp, errors
from backend.app.security import hash_password, verify_password
from backend.app.services import second_step, security_events
from backend.app.services.account_grants import close_sessions, consume, issue, rotate, verify_reset_code
from backend.app.services.device_name import device_name
from backend.app.services.notification_service import deliver_mail, system_smtp_config
from backend.app.services.security_events import Refused, note

router = APIRouter(prefix="/auth", tags=["Auth"])


class RegisteredTenant(Message):
    subdomain: str
    tenant_id: UUID


class ResetTicket(BaseModel):
    reset_token: str


class InstitutionMatch(BaseModel):
    code: str
    name: str


@router.post("/register", response_model=RegisteredTenant, status_code=status.HTTP_201_CREATED,
             responses=errors(400, 429), dependencies=[per_minute(5)])
async def register_tenant(
    request: Request, data: UserRegister, db: AsyncSession = SESSION
):
    # Allocate the tenant before the first INSERT. The unique index also handles concurrent signups.
    tenant_id = uuid4()
    await bind_tenant(db, tenant_id)
    new_tenant = Tenant(id=tenant_id, name=data.tenant_name, subdomain=data.subdomain.lower().strip())
    db.add(new_tenant)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        if exc.orig.sqlstate == "23505":
            raise HTTPException(400, "Bu subdomain başka bir dershane tarafından kullanılıyor.") from exc
        raise

    # 2. Kurum Müdürü (Admin) kullanıcısını oluştur
    new_user = User(
        tenant_id=new_tenant.id,
        first_name=data.first_name,
        last_name=data.last_name,
        email=data.email,
        password_hash=hash_password(data.password),
        role=UserRole.MUDUR,
        tc_no=data.tc_no,
        phone=data.phone,
    )
    db.add(new_user)
    await db.commit()

    return {
        "message": f"'{new_tenant.name}' dershanesi ve yönetici hesabı başarıyla oluşturuldu.",
        "subdomain": new_tenant.subdomain,
        "tenant_id": str(new_tenant.id),
    }


class RecoveryRequest(BaseModel):
    email: EmailStr
    subdomain: str | None = None


class Code(BaseModel):
    code: str = Field(min_length=1, max_length=128)


class RecoveryCode(RecoveryRequest):
    code: str = Field(max_length=128)


class Reset(BaseModel):
    reset_token: str = Field(default="", max_length=128, repr=False)
    password: SecretStr


async def limit_recovery(email: str, step: str, count: int):
    # Count every submitted address before lookup, including ambiguous or unknown accounts.
    key = sha256(email.strip().lower().encode()).hexdigest()
    if not await hit(RateLimitItemPerMinute(count), "password-reset", step, key):
        raise HTTPException(429, "Çok fazla istek. Lütfen daha sonra tekrar deneyin.")


async def lookup(db: AsyncSession, data: UserLogin | RecoveryRequest):
    email = data.email.strip().lower()
    code = (data.subdomain or "").strip().lower() or None
    candidates = (await db.scalars(
        text("SELECT * FROM public.login_tenants(:email, :code)"), {"email": email, "code": code},
    )).all()
    user = None
    if len(candidates) == 1:
        tenant_id = candidates[0]
        await bind_tenant(db, tenant_id)
        stmt = select(User).join(Tenant, Tenant.id == User.tenant_id).where(
            User.tenant_id == tenant_id, User.email == email, User.is_deleted.is_(False),
            Tenant.is_active.is_(True), Tenant.is_deleted.is_(False),
        )
        if code:
            stmt = stmt.where(Tenant.subdomain == code)
        if isinstance(data, RecoveryRequest):
            stmt = stmt.with_for_update(of=User)
        user = await db.scalar(stmt)

    return user


# 428 says that the password is right and the account also wants a code. The client sends the same form again with it.
@router.post("/login", response_model=Token, responses=errors(401, 403, 428, 429), dependencies=[per_minute(10)])
async def login(request: Request, response: Response, data: UserLogin, tasks: BackgroundTasks,
                db: AsyncSession = SESSION):
    user = await lookup(db, data)
    valid = verify_password(user.password_hash if user else None, data.password)
    if user is None or not valid:
        raise Refused(401, "Giriş bilgileri hatalı. Gerekirse kurum kodunu da girin.", "password_failed", account=user)

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Kullanıcı hesabı pasif durumdadır.",
        )

    factor = await second_step.factor_of(db, user)
    if factor and factor.confirmed_at:
        if not data.second_code.strip():
            raise HTTPException(428, "Doğrulama uygulamanızdaki kodu girin.")
        await second_step.limit(user)
        if not second_step.accept(user, factor, data.second_code):
            raise Refused(401, second_step.WRONG, "code_failed", account=user)

    record(db, user, "POST", "/auth/login")
    await security_events.entered(db, tasks, user)
    deadline, session_id = datetime.now(timezone.utc) + timedelta(days=7), uuid4()
    code = await issue(db, user, "refresh", deadline=deadline, session_id=session_id,
                       device=device_name(request.headers.get("user-agent", "")))
    return await signed_in(request, response, db, user, code, session_id, deadline)


def cookie_path(request: Request):
    """Browsers return the cookie only to this address, so it follows the version the client signed in through."""
    return request.scope["path"].rpartition("/")[0] + "/refresh"


def same_site_page(request: Request):
    """Browsers attach the cookie by themselves. Only our own pages may use it, clients without pages send no Origin."""
    origin = request.headers.get("origin")
    if origin and urlsplit(origin).netloc != request.url.netloc and origin not in settings.web_origins:
        raise HTTPException(403, "Oturum bu adresten yenilenemez.")


async def signed_in(request: Request, response: Response, db: AsyncSession, user: User, code: str,
                    session_id: UUID, deadline: datetime):
    tenant = await db.get(Tenant, user.tenant_id)

    access_token = create_access_token(
        subject=str(user.id),
        tenant_id=str(user.tenant_id),
        role=user.role.value,
        session_version=user.session_version,
        session_id=str(session_id),
    )
    response.set_cookie("dershane_refresh", code, path=cookie_path(request), httponly=True, samesite="strict",
                        secure=request.url.scheme == "https" or request.url.hostname not in ("localhost", "127.0.0.1"),
                        expires=deadline)
    response.headers["Cache-Control"] = "no-store"
    return Token(
        access_token=access_token,
        token_type="bearer",
        subdomain=tenant.subdomain if tenant else "",
    )


# The page keeps its access token in memory only, so every page load asks here. The limit covers one shared school address.
@router.post("/refresh", response_model=Token, responses=errors(401, 403, 429),
             dependencies=[per_minute(120), Depends(same_site_page)])
async def refresh(request: Request, response: Response, db: AsyncSession = SESSION):
    user, code, device = await rotate(db, request.cookies.get("dershane_refresh", ""),
                                      device_name(request.headers.get("user-agent", "")))
    return await signed_in(request, response, db, user, code, device.session_id, device.expires_at)


@router.post("/logout", status_code=204, responses=errors(401))
async def logout(request: Request, response: Response, user: CurrentUser, db: AsyncSession = SESSION):
    await db.execute(update(User).where(User.id == user.id, User.tenant_id == user.tenant_id).values(
        session_version=User.session_version + 1))
    await close_sessions(db, user)
    response.delete_cookie("dershane_refresh", path=cookie_path(request))


class OpenSession(BaseModel):
    id: UUID
    device: str
    started_at: Timestamp
    last_used_at: Timestamp
    current: bool


@router.get("/sessions", response_model=list[OpenSession], responses=errors(401))
async def open_sessions(request: Request, response: Response, user: CurrentUser,
                        db: AsyncSession = SESSION):
    """The devices signed in to the caller's own account, this one first.

    Sign-ins older than this list have no device name. They appear once they renew, most of them no longer can.
    """
    response.headers["Cache-Control"] = "no-store"
    return (await db.execute(text("""
        SELECT session_id AS id, device, created_at AS started_at,
               last_used_at, session_id=:current AS current
        FROM account_grants
        WHERE tenant_id=:t AND user_id=:u AND purpose='refresh' AND version=:v AND expires_at>clock_timestamp()
          AND device IS NOT NULL
        ORDER BY session_id=:current DESC, last_used_at DESC
    """), dict(t=user.tenant_id, u=user.id, v=user.session_version, current=request.state.session_id))).mappings().all()


@router.delete("/sessions", status_code=204, responses=errors(401))
async def close_other_sessions(request: Request, user: CurrentUser, db: AsyncSession = SESSION):
    if await close_sessions(db, user, keep=request.state.session_id):
        note(db, user, "sessions_closed", user.id)


@router.delete("/sessions/{session_id}", status_code=204, responses=errors(401, 404))
async def close_one_session(session_id: UUID, user: CurrentUser, db: AsyncSession = SESSION):
    if not await close_sessions(db, user, only=session_id):
        raise HTTPException(404, "Bu cihazın oturumu zaten kapalı.")
    note(db, user, "sessions_closed", user.id)


staff = require_roles([UserRole.MUDUR, UserRole.OGRETMEN, UserRole.OGRENCI_KOCU, UserRole.REHBERLIKCI])


class Password(BaseModel):
    password: SecretStr = Field(max_length=128)


class PasswordAndCode(Password):
    code: str = Field(min_length=1, max_length=40, repr=False)


class SecondStepState(BaseModel):
    enabled: bool
    since: Timestamp | None
    recovery_left: int
    required: bool


class SecondStepKey(BaseModel):
    """The key for the app: as text, as a link and as the dark squares of a QR code."""
    key: str
    address: str
    size: int
    drawing: str


class RecoveryCodes(BaseModel):
    recovery_codes: list[str]


async def check_password(user: User, data: Password):
    # An open session alone must not be enough to change how the account is protected.
    await second_step.limit(user)
    if not verify_password(user.password_hash, data.password.get_secret_value()):
        raise Refused(400, "Şifre hatalı.", "password_failed", account=user)


async def proven_factor(db: AsyncSession, user: User, data: PasswordAndCode):
    await check_password(user, data)
    factor = await second_step.factor_of(db, user)
    if not factor or not factor.confirmed_at:
        raise HTTPException(409, "İki adımlı doğrulama açık değil.")
    if not second_step.accept(user, factor, data.code):
        raise Refused(400, second_step.WRONG, "code_failed", account=user)
    return factor


async def required_for(db: AsyncSession, user: User) -> bool:
    tenant = await db.get(Tenant, user.tenant_id)
    return second_step.missing(user, tenant.preferences.get("security", {}).get("second_step"), False)


@router.get("/second-step", response_model=SecondStepState, responses=errors(401, 403))
async def second_step_state(response: Response, user: User = Depends(staff), db: AsyncSession = SESSION):
    response.headers["Cache-Control"] = "no-store"
    factor = await second_step.factor_of(db, user)
    ready = bool(factor and factor.confirmed_at)
    return {"enabled": ready, "since": factor.confirmed_at if ready else None,
            "recovery_left": len(factor.recovery) if ready else 0, "required": await required_for(db, user)}


@router.post("/second-step/start", response_model=SecondStepKey, responses=errors(400, 401, 403, 409, 429))
async def start_second_step(data: Password, response: Response, user: User = Depends(staff),
                            db: AsyncSession = SESSION):
    await check_password(user, data)
    response.headers["Cache-Control"] = "no-store"
    return await second_step.begin(db, user, (await db.get(Tenant, user.tenant_id)).name)


@router.post("/second-step/confirm", response_model=RecoveryCodes, responses=errors(400, 401, 403, 409, 429))
async def confirm_second_step(request: Request, data: Code, response: Response, user: User = Depends(staff),
                              db: AsyncSession = SESSION):
    await second_step.limit(user)
    factor = await second_step.factor_of(db, user)
    if not factor or factor.confirmed_at:
        raise HTTPException(409, "Kurulumu baştan başlatın.")
    if not second_step.accept(user, factor, data.code, recovery=False):
        raise HTTPException(400, second_step.WRONG)
    factor.confirmed_at = datetime.now(timezone.utc)
    note(db, user, "second_step_on", user.id)
    # Other devices signed in with the password alone.
    await close_sessions(db, user, keep=request.state.session_id)
    response.headers["Cache-Control"] = "no-store"
    return {"recovery_codes": second_step.new_recovery_codes(user, factor)}


@router.post("/second-step/recovery-codes", response_model=RecoveryCodes, responses=errors(400, 401, 403, 409, 429))
async def renew_recovery_codes(data: PasswordAndCode, response: Response, user: User = Depends(staff),
                               db: AsyncSession = SESSION):
    factor = await proven_factor(db, user, data)
    note(db, user, "recovery_renewed", user.id)
    response.headers["Cache-Control"] = "no-store"
    return {"recovery_codes": second_step.new_recovery_codes(user, factor)}


@router.post("/second-step/disable", status_code=204, responses=errors(400, 401, 403, 409, 429))
async def disable_second_step(data: PasswordAndCode, user: User = Depends(staff),
                              db: AsyncSession = SESSION):
    factor = await proven_factor(db, user, data)
    if await required_for(db, user):
        raise HTTPException(409, "Kurumunuz müdür hesaplarında iki adımlı doğrulama istiyor. Önce kurum ayarından kaldırın.")
    await db.delete(factor)
    note(db, user, "second_step_off", user.id)


@router.post("/forgot-password", response_model=Message, status_code=202, responses=errors(429, 503),
             dependencies=[per_minute(5)])
async def forgot_password(request: Request, data: RecoveryRequest, tasks: BackgroundTasks,
                          db: AsyncSession = SESSION):
    await limit_recovery(data.email, "send", 3)
    config = system_smtp_config()
    if not config:  # The same answer for every address, so it tells nothing about an account.
        raise HTTPException(503, "E-postayla kod gönderimi açık değil. Kurum müdürünüzden giriş kodu isteyin.")
    user = await lookup(db, data)
    if user and user.is_active:
        code = await issue(db, user, "reset")
        await db.commit()  # Release the user lock before the background delivery starts.
        tasks.add_task(deliver_mail, user.tenant_id, user.id, user.email, "Parola yenileme",
                       "15 dakika geçerli yenileme kodunuz\n" + code, config)
    return {"message": "Bu adres kayıtlıysa kod gönderildi. Kod 15 dakika geçerlidir. Gelmediyse istenmeyen posta "
                       "klasörüne bakın veya kurum müdürünüzden giriş kodu isteyin."}


@router.post("/password-reset/verify", response_model=ResetTicket, responses=errors(400, 429),
             dependencies=[per_minute(15)])
async def verify_password_code(data: RecoveryCode, response: Response, db: AsyncSession = SESSION):
    await limit_recovery(data.email, "verify", 8)
    user = await lookup(db, data)
    token = await verify_reset_code(db, user, data.code.strip()) if user and user.is_active else None
    await db.commit()  # Commit the attempt counter or token rotation before sending the response.
    if not token:
        return JSONResponse(status_code=400, content={
            "detail": "Kod geçersiz veya süresi dolmuş. Lütfen kontrol edip tekrar deneyin."},
            background=BackgroundTask(security_events.report, user.tenant_id, "reset_failed", subject=user.id) if user else None)
    response.headers["Cache-Control"] = "no-store"
    return {"reset_token": token}


@router.post("/reset-password", status_code=204, responses=errors(400, 422, 429), dependencies=[per_minute(5)])
async def reset_password(request: Request, response: Response, data: Reset,
                         db: AsyncSession = SESSION):
    password = data.password.get_secret_value()
    if not 12 <= len(password) <= 128:
        raise HTTPException(422, "Parola 12 ile 128 karakter arasında olmalı.")
    user = await consume(db, data.reset_token, "reset")
    record(db, user, "POST", "/auth/reset-password")
    note(db, user, "password_reset", user.id)
    user.password_hash = hash_password(password)
    user.session_version += 1
    await close_sessions(db, user)
    await db.commit()
    response.delete_cookie("dershane_refresh", path=cookie_path(request))


# The body is a JSON null. Older clients may parse it, so it is documented instead of removed.
@router.post("/request-verification", response_model=type(None), status_code=202, responses=errors(401, 429, 503),
             dependencies=[per_minute(5)])
async def request_verification(request: Request, user: CurrentUser, tasks: BackgroundTasks,
                               db: AsyncSession = SESSION):
    config = system_smtp_config()
    if not config:
        raise HTTPException(503, "E-posta hizmeti henüz yapılandırılmadı.")
    if not user.email_verified:
        code = await issue(db, user, "verify")
        tasks.add_task(deliver_mail, user.tenant_id, user.id, user.email, "E-posta doğrulama",
                       "15 dakika geçerli doğrulama kodunuz\n" + code, config)


@router.post("/verify-email", status_code=204, responses=errors(400, 401, 429), dependencies=[per_minute(5)])
async def verify_email(request: Request, data: Code, user: CurrentUser, db: AsyncSession = SESSION):
    verified = await consume(db, data.code, "verify", actor=user)
    verified.email_verified = True


@router.get("/institutions", response_model=list[InstitutionMatch], responses=errors(429),
            dependencies=[per_minute(30)])
async def search_institutions(
    request: Request, q: str = Query(min_length=1, max_length=100),
    db: AsyncSession = SESSION,
):
    result = await db.execute(text("SELECT code, name FROM public.search_institutions(:prefix)"), {"prefix": q})
    return result.mappings().all()
