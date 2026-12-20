from __future__ import annotations
"""
Subdomain Tabanlı Tenant Çözümleme Middleware'i
================================================================
Gelişmiş Multi-Tenant Çözümleme Middleware'i
API İstekleri için X-Tenant-ID Header'ı, Web/Tarayıcı için Subdomain/Domain 
ve Localhost testleri için JWT Bearer Token çözümleri sunar.
"""

import uuid

from sqlalchemy import select, or_
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from backend.app.database import AsyncSessionLocal, current_tenant_id_ctx
from backend.app.models import Tenant
from backend.app.core.jwt import decode_access_token  # JWT içinden tenant okumak için eklendi

# CORS preflight (OPTIONS) istekleri ve dokümantasyonlar tenant kontrolünden muaf tutulmalı
EXCLUDED_PATHS = {
    "/api/v1/auth/login",
    "/auth/login",
    "/docs",
    "/redoc",
    "/openapi.json", 
    "/auth/register",
    "/",
    "/api/v1/finance/webhook/payment-callback",
}

class TenantResolutionMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        host_header = request.headers.get("host", "").split(":")[0]
        print(f"🔍 Gelen İstek Yolu: {path} | Method: {request.method}")

        # Dokümantasyon, auth yolları, muaf yollar ve CORS OPTIONS isteklerinde tenant zorunluluğunu atla
        if (
            path in EXCLUDED_PATHS
            or path.startswith(("/docs", "/openapi", "/api/v1/auth/", "/auth/", "/api/v1/finance/webhook/"))
            or request.method == "OPTIONS"
        ):
            return await call_next(request)

        tenant_id = None
        
        # 1. Öncelik: X-Tenant-ID Header'ı (Mobil Uygulama & SPA / React / Next.js için)
        x_tenant_id = request.headers.get("X-Tenant-ID")

        async with AsyncSessionLocal() as session:
            if x_tenant_id:
                try:
                    parsed_uuid = uuid.UUID(x_tenant_id)
                    result = await session.execute(
                        select(Tenant.id).where(
                            Tenant.id == parsed_uuid,
                            Tenant.is_active.is_(True),
                            Tenant.is_deleted.is_(False) # Soft-delete kontrolü
                        )
                    )
                    tenant_id = result.scalar_one_or_none()
                except ValueError:
                    pass # Geçersiz UUID formatı ise diğer yöntemlere geç

            # 2. Öncelik: Host / Subdomain üzerinden tespit et (Canlı ortam için)
            if not tenant_id and host_header not in ["127.0.0.1", "localhost"]:
                subdomain = host_header.split(".")[0]
                result = await session.execute(
                    select(Tenant.id).where(
                        or_(
                            Tenant.subdomain == subdomain,
                            Tenant.domain == host_header
                        ),
                        Tenant.is_active.is_(True),
                        Tenant.is_deleted.is_(False)
                    )
                )
                tenant_id = result.scalar_one_or_none()

        # 3. Öncelik: Authorization (Bearer Token) içinden Otomatik Tenant Tespiti (Swagger ve Local Test kolaylığı)
        if not tenant_id:
            auth_header = request.headers.get("Authorization")
            if auth_header and auth_header.startswith("Bearer "):
                token_str = auth_header.split(" ")[1]
                try:
                    payload = decode_access_token(token_str)
                    token_tenant_id = payload.get("tenant_id")
                    if token_tenant_id:
                        tenant_id = uuid.UUID(str(token_tenant_id))
                except Exception:
                    pass

        # Hiçbir yöntemle bulunamadıysa veya tenant silinmiş/pasifse 403 dön
        if tenant_id is None:
            return JSONResponse(
                status_code=403,
                content={
                    "detail": "Geçerli, aktif veya yetkili bir dershane context'i (Tenant) bulunamadı."
                },
            )

        # 4. Tenant'ı Context'e ekle ve iş bitince KESİN olarak temizle (Memory Leak / Veri Sızıntısı engelleme)
        token = current_tenant_id_ctx.set(tenant_id)
        try:
            response = await call_next(request)
        finally:
            current_tenant_id_ctx.reset(token)
            
        return response