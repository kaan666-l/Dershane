from __future__ import annotations

from typing import Annotated, Any, Union
from uuid import UUID

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
try:
    from jwt.exceptions import InvalidTokenError
except ImportError:
    try:
        from jwt import InvalidTokenError
    except ImportError:
        # Eğer PyJWT içinde bu isim tamamen yoksa, standart Exception'ı takma ad olarak atıyoruz
        InvalidTokenError = Exception
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from .core.audit import record
from .core.jwt import decode_access_token
from .database import bind_tenant, current_tenant_id_ctx, SESSION
from .models import Tenant, User, UserRole
from .services import second_step
from .services.security_events import Refused

# OAuth2PasswordBearer yerine HTTPBearer kullanarak Swagger'da
# doğrudan token yapıştırabileceğiniz sade bir input kutucuğu sağlıyoruz.
oauth2_scheme = HTTPBearer()


async def get_current_user(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials, Depends(oauth2_scheme)],
    db: Annotated[AsyncSession, SESSION],
) -> User:
    """Bearer JWT'yi doğrular, ilgili User'ı yükler ve aktif tenant
    context'ini (hem Python contextvar hem PostgreSQL RLS oturum
    değişkenini) set eder. Geçersiz token / bulunamayan / pasif kullanıcı
    durumunda 401 Unauthorized döner."""
    
    # HTTPBearer objesinden saf JWT string'ini alıyoruz
    token = credentials.credentials

    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Kimlik bilgileri doğrulanamadı.",
        headers={"WWW-Authenticate": "Bearer"},
    )

    try:
        payload: dict[str, Any] = decode_access_token(token)
        user_id_raw = payload.get("sub")
        tenant_id_raw = payload.get("tenant_id")
        if user_id_raw is None or tenant_id_raw is None:
            raise credentials_exception
        user_id = UUID(user_id_raw)
        tenant_id = UUID(tenant_id_raw)
        session_id = UUID(payload.get("sid", ""))
    except (InvalidTokenError, ValueError):
        # InvalidTokenError: imza/format/expiry hatalı.
        # ValueError: "sub"/"tenant_id"/"sid" geçerli bir UUID değil.
        raise credentials_exception

    resolved = current_tenant_id_ctx.get()
    if resolved is not None and str(resolved) != str(tenant_id):
        request.state.account = tenant_id, user_id
        raise Refused(403, "Oturum ve kurum eşleşmiyor.", "other_institution")
    if db.info.get("request_tenant", tenant_id) != tenant_id:
        raise HTTPException(403, "Oturum ve kurum eşleşmiyor.")
    await bind_tenant(db, tenant_id)
    result = await db.execute(
        select(User, Tenant.preferences["security"]["second_step"].as_boolean(), second_step.enabled()).join(Tenant, Tenant.id == User.tenant_id).where(
            User.id == user_id, User.tenant_id == tenant_id, User.is_deleted.is_(False),
            Tenant.is_active.is_(True), Tenant.is_deleted.is_(False),
            # Kapatılan cihazın anahtarı, süresi dolmamış olsa da hemen geçersizdir.
            text("""EXISTS (SELECT 1 FROM account_grants g WHERE g.tenant_id=users.tenant_id AND g.user_id=users.id
                 AND g.session_id=:session AND g.purpose='refresh' AND g.expires_at>clock_timestamp())"""),
        ), {"session": session_id},
    )
    user, required, ready = result.one_or_none() or (None, None, False)

    if user is None or not user.is_active or payload.get("sv", 0) != user.session_version:
        raise credentials_exception

    # Ekstra güvenlik: token'daki tenant_id ile DB'den gelen User'ın
    # tenant'ı her zaman eşleşmelidir.
    if user.tenant_id != tenant_id:
        raise credentials_exception

    request.state.session_id = session_id
    request.state.second_step_missing = second_step.missing(user, required, ready)
    # Müdür kilitlenmez: kendi bilgilerini görür, kurulumu yapar veya çıkar. Diğer her şey kurulumdan sonra açılır.
    path = request.scope["route"].path
    if request.state.second_step_missing and path != "/users/me" and not path.startswith("/auth/"):
        raise HTTPException(403, "Kurumunuz müdür hesaplarında iki adımlı doğrulama istiyor. Önce kurulumu tamamlayın.")
    request.state.account = tenant_id, user_id
    if request.method in {"POST", "PATCH", "PUT", "DELETE"} and path not in OWN_RECORD:
        record(db, user, request.method, path)
    return user


# Bu işlemler geçmişe kendi ayrıntılı kaydını yazar.
OWN_RECORD = {"/users/me/privacy", "/consents/{key}/answer"}

# Route imzalarında tekrar tekrar `Depends(get_current_user)` yazmamak için.
CurrentUser = Annotated[User, Depends(get_current_user)]


def require_roles(allowed_roles: list[Union[UserRole, str]]):
    """Dependency factory: sadece `allowed_roles` içindeki role sahip
    kullanıcıların erişebildiği endpoint'ler için kullanılır.

    Hem enum hem düz string kabul eder (ikisi de eşdeğerdir):
        require_roles([UserRole.MUDUR])        # önerilen, tip-güvenli
        require_roles(["MUDUR", "OGRETMEN"])   # de çalışır
    """
    normalized_roles = frozenset(
        UserRole(role) if isinstance(role, str) else role for role in allowed_roles
    )

    async def _role_checker(current_user: CurrentUser) -> User:
        if current_user.role not in normalized_roles:
            allowed_str = ", ".join(role.value for role in normalized_roles)
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Bu işlem için yetkiniz yok. Gerekli rol(ler): {allowed_str}.",
            )
        return current_user

    return _role_checker