"""Issue one-use grants. Only a digest is persisted, scoped by tenant and purpose."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from secrets import token_urlsafe
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import bind_tenant
from ..models import Tenant, User


async def issue(db: AsyncSession, user: User, purpose: str, *, access: str = "", deadline=None):
    code = f"{user.tenant_id.hex}.{token_urlsafe(24)}"
    values = dict(t=user.tenant_id, u=user.id, purpose=purpose, version=user.session_version,
                  digest=sha256((code + access).encode()).digest(),
                  expiry=deadline or datetime.now(timezone.utc) + timedelta(minutes=15))
    await db.execute(text("""
        DELETE FROM account_grants WHERE tenant_id=:t AND user_id=:u
        AND (expires_at<=now() OR version<>:version OR (purpose=:purpose AND purpose<>'refresh'))
    """), values)
    await db.execute(text("""
        INSERT INTO account_grants(tenant_id,user_id,purpose,version,digest,expires_at)
        VALUES (:t,:u,:purpose,:version,:digest,:expiry)
    """), values)
    return code


async def consume(db: AsyncSession, code: str, purpose: str, *, access: str = "", actor: User | None = None):
    invalid = HTTPException(401 if purpose == "refresh" else 400, "Kod geçersiz veya süresi dolmuş.")
    try:
        tenant = UUID(hex=code.partition(".")[0])
    except ValueError:
        raise invalid
    if actor and actor.tenant_id != tenant:
        raise invalid
    await bind_tenant(db, tenant)
    row = (await db.execute(text("""
        DELETE FROM account_grants WHERE tenant_id=:t AND digest=:digest
        AND purpose=:purpose AND expires_at>now()
        RETURNING user_id,version,expires_at
    """), dict(t=tenant, digest=sha256((code + access).encode()).digest(), purpose=purpose))).one_or_none()
    if not row or (actor and actor.id != row.user_id):
        raise invalid
    user = await db.scalar(select(User).join(Tenant, Tenant.id == User.tenant_id).where(
        User.id == row.user_id, User.tenant_id == tenant, User.session_version == row.version,
        User.is_active.is_(True), User.is_deleted.is_(False),
        Tenant.is_active.is_(True), Tenant.is_deleted.is_(False)
    ).with_for_update(of=User).execution_options(populate_existing=True))
    if not user:
        raise invalid
    return user, row.expires_at
