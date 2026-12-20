from __future__ import annotations
"""
FastAPI Dependency'leri: Kimlik Doğrulama (Authentication) ve
Rol Tabanlı Yetkilendirme (RBAC)
================================================================
NOT: GRAPH_REPORT.md'nizde `get_current_user()` / `read_current_user()`
düğümleri zaten mevcuttu. `get_current_user` burada TUTARLILIK/ÇALIŞABİLİRLİK
için referans bir implementasyon olarak veriliyor — projenizde zaten
farklı bir imzayla mevcutsa, SADECE `require_roles` bloğunu (dosyanın alt
yarısı) kendi `dependencies.py`'nize ekleyin; `get_current_user`'ınızı
olduğu gibi bırakın. Tek şart: `require_roles`, `get_current_user`'ın bir
`User` ORM nesnesi (üzerinde `.role: UserRole` ve `.is_active: bool`
olan) döndürdüğünü varsayıyor.

⚠️ ÖNEMLİ — RLS ZAMANLAMA UYARISI (kendi implementasyonunuzu kontrol edin):
FastAPI, `get_current_user`'ın `db` parametresini (`Depends(get_db_session)`)
fonksiyon GÖVDESİ çalışmadan ÖNCE çözer. O an token henüz decode
edilmediği için `current_tenant_id_ctx` hâlâ `None`'dır — yani
`database.py`'deki `get_db_session` içindeki "SET LOCAL
app.current_tenant_id" satırı BU NOKTADA ÇALIŞMAZ (tenant henüz
bilinmiyor). Bu yüzden aşağıda, token decode edildikten HEMEN SONRA,
AYNI session üzerinde RLS oturum değişkenini EXPLICIT olarak yeniden set
ediyoruz. Bunu atlarsanız: RLS açık bir veritabanında get_current_user'ın
kendi kullanıcı sorgusu bile 0 satır döner (tenant_id, NULL'a hiçbir
zaman eşit değildir) ve authentication HER ZAMAN 401 ile başarısız olur.
Kendi get_current_user'ınızda bu adım yoksa, mutlaka ekleyin.

GÜNCELLEME ("Adım 2"): `decode_access_token` artık `app/security.py`
DEĞİL, `app/core/jwt.py`'dan import ediliyor (JWT, security.py'den ayrı
bir modüle taşındı). `require_roles`, artık hem `UserRole` enum hem de
düz string (ör. `require_roles(["MUDUR", "OGRETMEN"])`) kabul ediyor —
detay için require_roles'un docstring'ine bakınız.
"""
"""
FastAPI Dependency'leri: Kimlik Doğrulama (Authentication) ve
Rol Tabanlı Yetkilendirme (RBAC) (`app/dependencies.py`)
================================================================
"""


from typing import Annotated, Any, Union
from uuid import UUID

from fastapi import Depends, HTTPException, status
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

from .core.jwt import decode_access_token
from .database import current_tenant_id_ctx, get_db_session
from .models import Tenant, User, UserRole

# OAuth2PasswordBearer yerine HTTPBearer kullanarak Swagger'da
# doğrudan token yapıştırabileceğiniz sade bir input kutucuğu sağlıyoruz.
oauth2_scheme = HTTPBearer()


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials, Depends(oauth2_scheme)],
    db: Annotated[AsyncSession, Depends(get_db_session)],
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
    except (InvalidTokenError, ValueError):
        # InvalidTokenError: imza/format/expiry hatalı.
        # ValueError: "sub"/"tenant_id" geçerli bir UUID değil.
        raise credentials_exception

    resolved = current_tenant_id_ctx.get()
    if resolved is not None and str(resolved) != str(tenant_id):
        raise HTTPException(403, "Oturum ve kurum eşleşmiyor.")
    # An optional earlier dependency may already have started this transaction.
    if db.info.get("request_tenant") is None:
        db.info["request_tenant"] = tenant_id
        if db.in_transaction():
            await db.execute(text("SELECT set_config('app.current_tenant_id', :tenant, true)"),
                             {"tenant": str(tenant_id)})
    elif db.info["request_tenant"] != tenant_id:
        raise HTTPException(403, "Oturum ve kurum eşleşmiyor.")
    result = await db.execute(
        select(User).join(Tenant, Tenant.id == User.tenant_id).where(
            User.id == user_id, User.tenant_id == tenant_id, User.is_deleted.is_(False),
            Tenant.is_active.is_(True), Tenant.is_deleted.is_(False),
        )
    )
    user = result.scalar_one_or_none()

    if user is None or not user.is_active:
        raise credentials_exception

    # Ekstra güvenlik: token'daki tenant_id ile DB'den gelen User'ın
    # tenant'ı her zaman eşleşmelidir.
    if user.tenant_id != tenant_id:
        raise credentials_exception

    return user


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