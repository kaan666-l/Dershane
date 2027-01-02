"""
Kurum (Tenant) Yönetim Ayarları (`app/routers/tenant.py`)
================================================================
Kurum müdürlerinin kendi SMTP ve marka ayarlarını güncelleyebileceği uç noktalar.
"""

from __future__ import annotations

import uuid
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile, status
from fastapi.responses import FileResponse
from limits import RateLimitItemPerMinute
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.throttle import get_remote_address, hit
from ..core.data_inventory import INVENTORY
from ..database import SESSION
from ..dependencies import CurrentUser, require_roles
from ..models import DeviceToken, Tenant, User, UserRole
from ..schemas.institution import DataRecord, Enrolment, Events, Finance, Hours, Identity, Papers, Policy, Rules, Security, SettingsChange
from ..schemas.responses import Message, Timestamp, download as file_docs, errors
from ..services import deliveries, second_step
from ..services.institution import LOGO_LIMIT, change_logo, logo_dir, logo_key, usage
from ..services.notification_service import _send_real_email, push_open, smtp_config, validate_server
from ..services.security_events import note
from ..services.uploads import receive

router = APIRouter(prefix="/tenants", tags=["Tenant Settings"], responses=errors(401, 403))


manager = require_roles([UserRole.MUDUR])


class SettingsOut(BaseModel):
    code: str
    logo: str | None
    identity: Identity
    rules: Rules
    hours: Hours
    working_hours_configured: bool
    privacy: Policy
    finance: Finance
    security: Security
    data: DataRecord
    enrolment: Enrolment
    papers: Papers


class UsageOut(BaseModel):
    students: int
    staff: int
    contracts: int
    homeworks: int
    sessions: int
    files: int
    bytes: int
    limit: int
    scanned: bool


class DataKind(BaseModel):
    """One kind of personal data. What the institution decided about it is in settings.data.rules."""
    key: str
    title: str
    people: str
    data: str
    purpose: str
    readers: str
    suggestion: str


class FailedDelivery(BaseModel):
    id: uuid.UUID
    person: str
    channel: Literal["mail", "push"]
    title: str
    reason: str
    created_at: Timestamp


class DeliveriesOut(BaseModel):
    """Which channels work, and what could not be delivered in the last 30 days."""
    mail: bool
    codes: bool
    push: Literal["open", "closed", "unready"]
    sent: int
    failed: list[FailedDelivery]


class LogoOut(BaseModel):
    logo: str | None


async def locked_tenant(db, user):
    return await db.scalar(select(Tenant).where(
        Tenant.id == user.tenant_id, Tenant.is_deleted.is_(False)
    ).with_for_update().execution_options(populate_existing=True))


def settings_view(tenant):
    prefs = tenant.preferences
    policies = prefs.get("policies", [])
    return {
        "code": tenant.subdomain, "logo": logo_key(tenant),
        "identity": Identity(name=tenant.name, search_visible=tenant.search_visible, **prefs.get("identity", {})),
        "rules": Rules(**prefs.get("rules", {})),
        "hours": Hours(**prefs.get("hours", {})),
        "working_hours_configured": "hours" in prefs,
        "privacy": Policy(**policies[-1]) if policies else Policy(),
        "finance": Finance(**prefs.get("finance", {})),
        "security": Security(**prefs.get("security", {})),
        "data": DataRecord(**prefs.get("data", {})),
        "enrolment": Enrolment(**prefs.get("enrolment", {})),
        "papers": Papers(**prefs.get("papers", {})),
    }


@router.get("/me/settings", response_model=SettingsOut)
async def read_settings(user: User = Depends(manager), db: AsyncSession = SESSION):
    return settings_view(await db.get(Tenant, user.tenant_id))


@router.patch("/me/settings", response_model=SettingsOut, responses=errors(409, 422))
async def save_settings(data: SettingsChange, user: User = Depends(manager), db: AsyncSession = SESSION):
    tenant = await locked_tenant(db, user)
    prefs = tenant.preferences.copy()
    sections = data.model_dump(mode="json", exclude_none=True)
    if not sections:
        raise HTTPException(422, "Kaydedilecek bir ayar seçin.")
    if data.security and data.security.second_step and not await db.scalar(
            select(second_step.enabled()).select_from(User).where(User.id == user.id, User.tenant_id == user.tenant_id)):
        raise HTTPException(409, "Önce Profilim sayfasında kendi hesabınızın iki adımlı doğrulamasını açın.")
    if identity := sections.get("identity"):
        tenant.name = identity.pop("name")
        tenant.search_visible = identity.pop("search_visible")
    if policy := sections.pop("privacy", None):
        previous = prefs.get("policies", [])
        current = previous[-1] if previous else Policy().model_dump(mode="json")
        if policy["label"] == current["label"]:
            if any(policy[k] != current[k] for k in ("notice", "effective")):
                raise HTTPException(409, "Metni veya tarihi değiştirdiğinizde sürümü artırın.")
            if previous:
                previous = previous[:-1]
        else:
            def number(label):
                return tuple(map(int, label[1:].split(".")))
            if number(policy["label"]) <= number(current["label"]):
                raise HTTPException(409, "Önceki sürümden daha büyük bir numara yazın.")
        prefs["policies"] = [*previous, policy]
    if data.security and data.security.second_step != Security(**prefs.get("security", {})).second_step:
        note(db, user, "rule_on" if data.security.second_step else "rule_off")
    if new := data.enrolment:
        old = Enrolment(**prefs.get("enrolment", {}))
        if new.reviewed_on and not new.same_lists(old) and (new.reviewed_by, new.reviewed_on) == (old.reviewed_by, old.reviewed_on):
            sections["enrolment"] |= dict(reviewed_by="", reviewed_on=None)  # Nobody has read the new list yet.
    tenant.preferences = {**prefs, **sections}
    if not push_open(tenant):  # A closed channel keeps no addresses.
        await db.execute(delete(DeviceToken).where(DeviceToken.tenant_id == tenant.id))
    await db.commit()
    return settings_view(tenant)


@router.get("/me/data-inventory", response_model=list[DataKind])
async def read_inventory(_: User = Depends(manager)):
    return [dict(kind, key=key) for key, kind in INVENTORY.items()]


@router.get("/me/usage", response_model=UsageOut)
async def read_usage(user: User = Depends(manager), db: AsyncSession = SESSION):
    return await usage(db, user.tenant_id)


@router.get("/me/deliveries", response_model=DeliveriesOut)
async def read_deliveries(user: User = Depends(manager), db: AsyncSession = SESSION):
    return await deliveries.overview(db, user.tenant_id)


@router.put("/me/logo", response_model=LogoOut, responses=errors(413, 415, 422, 429, 503))
async def upload_logo(file: UploadFile, user: User = Depends(manager), db: AsyncSession = SESSION):
    data, _ = await receive(db, user, file, LOGO_LIMIT)
    return await change_logo(db, await locked_tenant(db, user), data, file.filename or "", file.content_type)


@router.delete("/me/logo", response_model=LogoOut)
async def remove_logo(user: User = Depends(manager), db: AsyncSession = SESSION):
    return await change_logo(db, await locked_tenant(db, user))


@router.get("/me/logo/{key}", response_class=FileResponse,
            responses=file_docs("image/png", "image/jpeg", "image/webp") | errors(404))
async def read_logo(key: str, user: CurrentUser, db: AsyncSession = SESSION):
    tenant = await db.get(Tenant, user.tenant_id)
    if key != logo_key(tenant) or not (logo_dir(tenant) / key).is_file():
        raise HTTPException(404, "Logo bulunamadı.")
    return FileResponse(logo_dir(tenant) / key, headers={"Cache-Control": "private, no-store"})


class Visibility(BaseModel):
    search_visible: bool


@router.get("/me/visibility", response_model=Visibility)
async def get_visibility(
    user: User = Depends(require_roles([UserRole.MUDUR])),
    db: AsyncSession = SESSION,
):
    tenant = await db.get(Tenant, user.tenant_id)
    return Visibility(search_visible=tenant.search_visible)


@router.patch("/me/visibility", response_model=Visibility)
async def set_visibility(
    data: Visibility, user: User = Depends(require_roles([UserRole.MUDUR])),
    db: AsyncSession = SESSION,
):
    tenant = await db.get(Tenant, user.tenant_id)
    tenant.search_visible = data.search_visible
    await db.commit()
    return data


class TenantSmtpUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    smtp_server: Optional[str] = Field(None, max_length=255, pattern=r"^[a-zA-Z0-9.-]+$")
    smtp_port: Optional[int] = Field(None, ge=1, le=65535)
    sender: str = Field("", max_length=100, pattern=r"^[^\r\n]*$")
    events: Events | None = None
    smtp_username: Optional[str] = Field(None, min_length=1, max_length=255, pattern=r"^[^\r\n]+$")
    smtp_password: Optional[str] = Field(None, repr=False, json_schema_extra={"writeOnly": True})
    smtp_from_email: Optional[EmailStr] = None


class TenantSettingsOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    
    id: uuid.UUID
    name: str
    smtp_server: Optional[str] = None
    smtp_port: Optional[int] = None
    smtp_username: Optional[str] = None
    smtp_from_email: Optional[str] = None
    sender: str = ""
    events: Events
    # Güvenlik açısından şifreyi (smtp_password) dışarıya (response olarak) asla dönmüyoruz!


def mail_view(tenant):
    return TenantSettingsOut(
        id=tenant.id, name=tenant.name, smtp_server=tenant.smtp_server, smtp_port=tenant.smtp_port,
        smtp_username=tenant.smtp_username, smtp_from_email=tenant.smtp_from_email,
        sender=tenant.preferences.get("sender", ""), events=Events(**tenant.preferences.get("events", {})),
    )


@router.get("/me/smtp-settings", response_model=TenantSettingsOut)
async def get_tenant_smtp_settings(
    current_user: User = Depends(require_roles([UserRole.MUDUR])),
    db: AsyncSession = SESSION,
):
    """
    Giriş yapan müdürün bağlı olduğu kurumun mevcut SMTP ayarlarını getirir.
    """
    tenant = await db.get(Tenant, current_user.tenant_id)
    return mail_view(tenant)


@router.patch("/me/smtp-settings", response_model=TenantSettingsOut, responses=errors(404, 422))
async def update_tenant_smtp_settings(
    payload: TenantSmtpUpdate,
    current_user: User = Depends(require_roles([UserRole.MUDUR])),
    db: AsyncSession = SESSION,
):
    """
    Kurum müdürünün kendi özel SMTP sunucu ve şifre bilgilerini güncellemesini sağlar.
    Değer gönderilmeyen alanlar değiştirilmez (Partial update).
    """
    tenant = await locked_tenant(db, current_user)
    if not tenant:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Kurum kaydı bulunamadı.",
        )

    # Gelen verileri güncelle (Eğer alan None değilse)
    update_data = payload.model_dump(exclude_unset=True)
    prefs = tenant.preferences.copy()
    if "events" in update_data:
        prefs["events"] = {**prefs.get("events", {}), **(update_data.pop("events") or {})}
    if "sender" in update_data:
        prefs["sender"] = update_data.pop("sender").strip()
    tenant.preferences = prefs
    if update_data.get("smtp_password") is not None and not 1 <= len(update_data["smtp_password"]) <= 1024:
        raise HTTPException(422, "Uygulama şifresini kontrol edin.")
    if any(key in update_data and update_data[key] != getattr(tenant, key)
           for key in ("smtp_server", "smtp_port", "smtp_username")) and "smtp_password" not in update_data:
        raise HTTPException(422, "Hesap veya bağlantı değiştiğinde uygulama şifresini yeniden girin.")
    if any(getattr(tenant, field) != value for field, value in update_data.items()):
        note(db, current_user, "mail_changed")
    for field, value in update_data.items():
        setattr(tenant, field, value)

    if any((tenant.smtp_server, tenant.smtp_port, tenant.smtp_username, tenant.smtp_password, tenant.smtp_from_email)):
        if not (tenant.smtp_server and tenant.smtp_username and tenant.smtp_password):
            raise HTTPException(422, "E-posta adresini, bağlantı bilgilerini ve uygulama şifresini tamamlayın.")
        await validate_server(tenant.smtp_server, tenant.smtp_port or 587)
    await db.commit()
    return mail_view(tenant)


@router.post("/me/test-email", response_model=Message, responses=errors(400, 429, 502, 503))
async def test_mail(request: Request, user: User = Depends(manager), db: AsyncSession = SESSION):
    if request.query_params or await request.body() not in (b"", b"null", b"{}"):
        raise HTTPException(400, "Deneme iletisi yalnızca kendi hesabınıza gönderilebilir.")
    for scope in (get_remote_address(request), str(user.tenant_id)):
        if not await hit(RateLimitItemPerMinute(3), "test-email", scope):
            raise HTTPException(429, "Bir dakika içinde en fazla üç deneme yapabilirsiniz.")
    config = smtp_config(await db.get(Tenant, user.tenant_id))
    if not config:
        raise HTTPException(503, "Gönderim hesabı hazır değil. Sistem yöneticinizle görüşün.")
    error = await _send_real_email(user.email, "Gönderim denemesi", "Kurum e-posta ayarlarınız çalışıyor.", config)
    if error:
        raise HTTPException(502, error)
    return {"message": "Deneme iletisi giriş yaptığınız e-posta adresine gönderildi."}
