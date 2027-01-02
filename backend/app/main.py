import asyncio
import re
from base64 import b64encode
from contextlib import asynccontextmanager, suppress
from hashlib import sha256

from backend.app.routers import auth, availability, calls, candidates, class_schedules, classrooms, consents, dashboard, data_requests, enrolments, holidays, homework, notifications, parent, student_papers, study_sessions, study_waits, teacher_notes, tenant, terms
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException as StarletteHTTPException

from backend.app import database
from backend.app.core.config import settings
from backend.app.core.request_log import (
    HEADER, VERSION, RequestLogMiddleware, SafeErrorMiddleware, start_access_log, validation_error,
)
from backend.app.core.throttle import limiter, per_minute

from backend.app.middleware import TenantResolutionMiddleware
from backend.app.routers import users
from backend.app.finance.router import router as finance_router
from backend.app.guidance.router import router as guidance_router
from backend.app.portal.router import router as portal_router
from backend.app.guidance.personal import router as personal_exams_router
from backend.app.schemas.responses import StatusMessage, errors
from backend.app.services.finance_reminders import run_periodically
from backend.app.services.security_events import refusal


@asynccontextmanager
async def lifespan(_: FastAPI):
    start_access_log()
    reminders = asyncio.create_task(run_periodically())
    try:
        yield
    finally:
        reminders.cancel()
        with suppress(asyncio.CancelledError):
            await reminders


app = FastAPI(
    lifespan=lifespan,
    title="Dershane SaaS API",
    description="Multi-Tenant SaaS Dershane Yönetim Sistemi",
    version="1.0.0",
)

app.state.limiter = limiter
app.add_exception_handler(StarletteHTTPException, refusal)
app.add_exception_handler(RequestValidationError, validation_error)

# Son eklenen katman en dışta çalışır. Sıra içten dışa: kurum, beklenmeyen hata, CORS, istek kaydı, güvenlik başlıkları.
# Böylece erken 403 ve 500 ile CORS katmanının yanıtladığı OPTIONS da bütün başlıkları alır.
app.add_middleware(TenantResolutionMiddleware)
app.add_middleware(SafeErrorMiddleware)

SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    "Referrer-Policy": "same-origin",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "X-XSS-Protection": "1; mode=block",
    "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
}


def docs_policy(page: bytes) -> str:
    """Swagger UI ve ReDoc'un kullandığı kaynaklar. Satır içi betiklerden yalnız bu sayfadakiler özetiyle açılır."""
    hashes = "".join(
        f" 'sha256-{b64encode(sha256(script).digest()).decode()}'"
        for script in re.findall(rb"<script>(.*?)</script>", page, re.S)
    )
    return (
        "default-src 'none'; "
        "script-src https://cdn.jsdelivr.net/npm/swagger-ui-dist@5/swagger-ui-bundle.js "
        f"https://cdn.jsdelivr.net/npm/redoc@2/bundles/redoc.standalone.js{hashes}; "
        "style-src 'unsafe-inline' https://cdn.jsdelivr.net/npm/swagger-ui-dist@5/swagger-ui.css "
        "https://fonts.googleapis.com; "
        "font-src https://fonts.gstatic.com; "
        "img-src 'self' data: https://fastapi.tiangolo.com/img/favicon.png https://cdn.redoc.ly/redoc/; "
        "connect-src 'self'; worker-src blob:; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
    )


class SecurityHeadersMiddleware:
    """En dış katman. Dokümantasyon sayfaları dışındaki yanıt gövdelerini bekletmez."""

    def __init__(self, app, docs):
        self.app = app
        self.docs = docs

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        held, page = None, b""

        async def send_secure(message):
            nonlocal held, page
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers.update(SECURITY_HEADERS)
                if (scope["path"] in self.docs and message["status"] == 200
                        and headers.get("content-type", "").startswith("text/html")):
                    held = message  # Başlık, sayfanın betik özetleri bilinince gönderilir.
                    return
            elif held:
                page += message.get("body", b"")
                if message.get("more_body"):
                    return
                MutableHeaders(scope=held)["Content-Security-Policy"] = docs_policy(page)
                await send(held)
                message = {"type": "http.response.body", "body": page}
            await send(message)

        await self.app(scope, receive, send_secure)


app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.web_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=[HEADER],
)
app.add_middleware(RequestLogMiddleware)
app.add_middleware(
    SecurityHeadersMiddleware, docs={app.docs_url, app.redoc_url, app.swagger_ui_oauth2_redirect_url},
)

# Router Bağlantıları
app.include_router(finance_router)
app.include_router(guidance_router)
app.include_router(portal_router)
# Geçerli adresler /api/v1 altındadır. Aynı yönlendiriciler eski istemciler için kök yollarda da açık kalır.
# Kök yolların kaldırılması ayrı karardır, kullanımını core/api_usage.py ölçer.
for router in (
    auth.router, users.router, study_waits.router, study_sessions.router, availability.router, holidays.router, notifications.router,
    classrooms.router, class_schedules.router, dashboard.router, parent.router, homework.router, tenant.router,
    personal_exams_router, teacher_notes.router, consents.router, data_requests.router, enrolments.router, candidates.router, terms.router, student_papers.router, calls.router,
):
    app.include_router(router, prefix=VERSION)
    app.include_router(router, deprecated=True)

# 🧱 Root endpoint'ine test amaçlı kota koyduk (Dakikada en fazla 10 istek)
@app.get("/", response_model=StatusMessage, responses=errors(429), dependencies=[per_minute(10)])
async def root():
    return {"status": "ok", "message": "Dershane SaaS API zırhlı bir şekilde çalışıyor."}


NO_STORE = {"Cache-Control": "no-store"}
READY_LIMIT = 2  # Saniye. Havuzda bekleme, bağlantı ve sorgu birlikte.
app.state.ready_probe = None


async def probe_database():
    """Run one statement as the runtime role. Return the error class, because the error text may hold the address."""
    try:
        async with asyncio.timeout(READY_LIMIT), database.engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
    except Exception as exc:
        return type(exc).__name__
    return None


@app.get("/health", response_model=StatusMessage)
async def health(response: Response):
    response.headers.update(NO_STORE)
    return {"status": "ok", "message": "Uygulama çalışıyor."}


@app.get("/ready", response_model=StatusMessage, responses=errors(503))
async def ready(request: Request, response: Response):
    # Aynı anda gelen istekler tek denemeyi paylaşır, havuzdan en çok bir bağlantı kullanılır.
    probe = app.state.ready_probe
    if probe is None or probe.done():
        probe = app.state.ready_probe = asyncio.create_task(probe_database())
    # Sürücü, zaman aşımından sonra bağlantıyı kapatmak için de bekler. Yanıt o temizliği beklemez.
    await asyncio.wait({probe}, timeout=READY_LIMIT)
    error = probe.result() if probe.done() else "TimeoutError"
    if error:
        request.state.error_class = error  # Yalnız istek kaydına yazılır.
        raise HTTPException(503, "Hizmet şu anda hazır değil.", headers=NO_STORE)
    response.headers.update(NO_STORE)
    return {"status": "ok", "message": "Hizmet hazır."}