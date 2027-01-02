"""
JWT Access Token Oluşturma ve Doğrulama — `app/core/jwt.py`
================================================================
Bu içerik ÖNCEDEN `app/security.py` içindeydi; "Adım 2" kapsamında ayrı
bir modüle taşındı (security.py artık sadece parola hash'leme + KVKK
alan şifrelemesine odaklanıyor, JWT'den tamamen bağımsız).

⚠️ KIRILMA UYARISI: `app/routers/auth.py`'nizdeki `login()` fonksiyonu
muhtemelen `from .security import create_access_token` şeklinde bir
import içeriyor (grafik analizi, login()'in security.py community'siyle
yoğun bağlantılı olduğunu gösterdi). Bunu
    from .core.jwt import create_access_token
olarak GÜNCELLEYİN. Güvenlik ağı olarak `create_access_token`/
`decode_access_token`, `app/security.py` üzerinden de (geriye dönük
uyumluluk amaçlı, DEPRECATED olarak işaretli) hâlâ erişilebilir — yani
importu güncellemeyi unutursanız hemen kırılmaz, ama yeni kodda bu
dosyadan import edin.

Claim'ler:
- "sub"      : User.id (str UUID). JWT standardında (RFC 7519) "subject"
                 claim'i için KAYITLI isim budur; kavramsal olarak
                 "user_id" ile aynı şeydir. Claim key'ini literal
                 "user_id" YAPMADIM — hem standarda uyum hem de zaten
                 üretimde çalışan decode_access_token ile geriye dönük
                 uyumluluk için "sub" korundu.
- "tenant_id": User.tenant_id (str UUID). get_current_user bunu okuyup
                 hem Python tenant context'ini hem PostgreSQL RLS oturum
                 değişkenini set eder.
- "sid"      : Cihazın oturum kaydı (account_grants.session_id). Kayıt silinince
                 anahtar, süresi dolmadan geçersiz olur.
- "role"     : User.role.value. SADECE bilgi/log amaçlıdır — yetkilendirme
                 kararı (require_roles) DB'den taze okunan
                 current_user.role üzerinden verilir, token'daki bu
                 alandan DEĞİL (token üretildikten sonra rol değişmiş
                 olabilir; token'a güvenmek "stale yetki" riski taşır).

NOT (dosya adı hakkında): Bu dosya `app/core/jwt.py` olarak adlandırıldı
ve içinde `import jwt` (üçüncü parti PyJWT) var. Python'un mutlak import
çözümlemesi sayesinde bu KENDİ KENDİNİ import etme riski TAŞIMAZ —
`import jwt` her zaman `sys.path`'teki (site-packages) gerçek PyJWT
paketini bulur, `app.core.jwt`'nin kendisini değil. Sadece bilginize.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4
from typing import Any, Optional

import jwt

from .config import settings


def create_access_token(
    *,
    subject: str,
    tenant_id: str,
    role: str,
    session_version: int = 0,
    session_id: str = "",
    expires_delta: Optional[timedelta] = None,
) -> str:
    """JWT access token üretir.

- subject: User.id (str UUID) -> "sub" claim'i.
- tenant_id: User.tenant_id (str UUID) -> get_current_user bunu
      okuyup tenant izolasyonunu (ORM filtresi + RLS) devreye sokar.
- role: User.role.value -> sadece bilgi/log amaçlıdır (yukarıdaki
      docstring'e bakınız).
    """
    expire = datetime.now(timezone.utc) + (
        expires_delta or timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    )
    to_encode: dict[str, Any] = {
        "sub": subject,
        "tenant_id": tenant_id,
        "role": role,
        "sv": session_version,
        "sid": session_id,
        "jti": uuid4().hex,
        "exp": expire,
    }
    return jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def decode_access_token(token: str) -> dict[str, Any]:
    """Token'ı doğrular ve payload'ı döner.

    Geçersiz/süresi dolmuş token'da `jwt.InvalidTokenError` (ve alt
    sınıfları, ör. `ExpiredSignatureError`) fırlatır; çağıran taraf
    (`dependencies.get_current_user`) bunu yakalayıp 401 döndürmelidir.
    """
    return jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])