"""Issue one-use grants. Only a digest is persisted, scoped by tenant and purpose.

A "refresh" row is one signed-in device. Its code changes on every use, its session_id stays.
"""
import hmac
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from secrets import randbelow, token_urlsafe
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.config import settings
from ..database import bind_tenant
from ..models import Tenant, User


def reset_code_digest(user: User, code: str) -> bytes:
    # A short code must not be checkable from a database dump alone.
    value = f"reset-code:{user.tenant_id}:{user.id}:{user.session_version}:{user.email}:{code}"
    return hmac.digest(settings.HMAC_INDEX_KEY.encode(), value.encode(), "sha256")


def reset_token_digest(token: str) -> bytes:
    # Distinct from legacy grants and from codes, even for pre-upgrade rows.
    return sha256(("reset-token:" + token).encode()).digest()


def new_code(tenant_id: UUID) -> str:
    return f"{tenant_id.hex}.{token_urlsafe(24)}"


async def issue(db: AsyncSession, user: User, purpose: str, *, deadline=None, session_id=None, device=None):
    if purpose == "reset":
        code = f"{randbelow(1_000_000):06d}"
        digest = reset_code_digest(user, code)
    else:
        code = new_code(user.tenant_id)
        digest = sha256(code.encode()).digest()
    values = dict(t=user.tenant_id, u=user.id, purpose=purpose, version=user.session_version,
                  digest=digest, failures=0 if purpose == "reset" else None,
                  session=session_id or uuid4(), device=device,
                  expiry=deadline or datetime.now(timezone.utc) + timedelta(minutes=15))
    await db.execute(text("""
        DELETE FROM account_grants WHERE tenant_id=:t AND user_id=:u
        AND (expires_at<=now() OR version<>:version OR (purpose=:purpose AND purpose<>'refresh'))
    """), values)
    await db.execute(text("""
        INSERT INTO account_grants(tenant_id,user_id,purpose,version,digest,expires_at,reset_failures,session_id,device)
        VALUES (:t,:u,:purpose,:version,:digest,:expiry,:failures,:session,:device)
    """), values)
    return code


async def verify_reset_code(db: AsyncSession, user: User, code: str) -> str | None:
    params = dict(t=user.tenant_id, u=user.id, v=user.session_version)
    row = (await db.execute(text("""
        SELECT digest FROM account_grants
        WHERE tenant_id=:t AND user_id=:u AND version=:v AND purpose='reset'
          AND reset_failures < 5 AND expires_at > clock_timestamp()
        FOR UPDATE
    """), params)).one_or_none()
    if not row:
        return None
    params["digest"] = row.digest
    if not hmac.compare_digest(row.digest, reset_code_digest(user, code)):
        await db.execute(text("""
            UPDATE account_grants SET reset_failures=reset_failures+1
            WHERE tenant_id=:t AND user_id=:u AND digest=:digest AND purpose='reset'
        """), params)
        return None

    # Rotate in place. A NULL counter can no longer match the code query.
    token = f"{user.tenant_id.hex}.{token_urlsafe(32)}"
    updated = await db.execute(text("""
        UPDATE account_grants SET digest=:new_digest, reset_failures=NULL,
               expires_at=clock_timestamp()+interval '5 minutes'
        WHERE tenant_id=:t AND user_id=:u AND digest=:digest AND purpose='reset'
          AND expires_at > clock_timestamp()
    """), dict(params, new_digest=reset_token_digest(token)))
    return token if updated.rowcount == 1 else None


async def active_user(db: AsyncSession, tenant: UUID, row) -> User | None:
    return await db.scalar(select(User).join(Tenant, Tenant.id == User.tenant_id).where(
        User.id == row.user_id, User.tenant_id == tenant, User.session_version == row.version,
        User.is_active.is_(True), User.is_deleted.is_(False),
        Tenant.is_active.is_(True), Tenant.is_deleted.is_(False)
    ).with_for_update(of=User).execution_options(populate_existing=True))


async def rotate(db: AsyncSession, code: str, device: str):
    """Give a signed-in device its next code. Returns the user, the code and the row of the device.

    The row is updated in place: a request that signs this device out meanwhile waits and then still finds it.
    """
    invalid = HTTPException(401, "Oturum sona erdi. Yeniden giriş yapın.")
    try:
        tenant = UUID(hex=code.partition(".")[0])
    except ValueError:
        raise invalid
    await bind_tenant(db, tenant)
    fresh = new_code(tenant)
    row = (await db.execute(text("""
        UPDATE account_grants SET digest=:fresh, device=:device, last_used_at=clock_timestamp()
        WHERE tenant_id=:t AND digest=:digest AND purpose='refresh' AND expires_at>clock_timestamp()
        RETURNING user_id,version,expires_at,session_id
    """), dict(t=tenant, digest=sha256(code.encode()).digest(), fresh=sha256(fresh.encode()).digest(),
               device=device))).one_or_none()
    user = row and await active_user(db, tenant, row)
    if not user:
        raise invalid
    return user, fresh, row


async def close_sessions(db: AsyncSession, user: User, *, only: UUID | None = None, keep: UUID | None = None) -> int:
    """Sign devices out: one of them, all but one, or all. Their access and notifications stop together."""
    chosen, params = "", dict(t=user.tenant_id, u=user.id)
    if only:
        chosen, params["session"] = "AND session_id=:session", only
    elif keep:
        chosen, params["session"] = "AND session_id IS DISTINCT FROM :session", keep
    closed = await db.execute(text(f"""
        DELETE FROM account_grants WHERE tenant_id=:t AND user_id=:u AND purpose='refresh' {chosen}
    """), params)
    if closed.rowcount or not only:
        await db.execute(text(f"DELETE FROM device_tokens WHERE tenant_id=:t AND user_id=:u {chosen}"), params)
        user.fcm_token = None  # The old single address does not say which device it belongs to.
    return closed.rowcount


async def consume(db: AsyncSession, code: str, purpose: str, *, actor: User | None = None):
    invalid = HTTPException(400, "Kod geçersiz veya süresi dolmuş.")
    try:
        tenant = UUID(hex=code.partition(".")[0])
    except ValueError:
        raise invalid
    if actor and actor.tenant_id != tenant:
        raise invalid
    await bind_tenant(db, tenant)
    digest = reset_token_digest(code) if purpose == "reset" else sha256(code.encode()).digest()
    params = dict(t=tenant, digest=digest, purpose=purpose)
    if purpose == "reset":
        # Match the user -> grant lock order used by concurrent resend/verification requests.
        await db.execute(text("""
            SELECT u.id FROM users u JOIN account_grants g
              ON g.tenant_id=u.tenant_id AND g.user_id=u.id
            WHERE g.tenant_id=:t AND g.digest=:digest AND g.purpose=:purpose
            FOR UPDATE OF u
        """), params)
    row = (await db.execute(text("""
        DELETE FROM account_grants WHERE tenant_id=:t AND digest=:digest
        AND purpose=:purpose AND reset_failures IS NULL AND expires_at>clock_timestamp()
        RETURNING user_id,version
    """), params)).one_or_none()
    if not row or (actor and actor.id != row.user_id):
        raise invalid
    user = await active_user(db, tenant, row)
    if not user:
        raise invalid
    return user
