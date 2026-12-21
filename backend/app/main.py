from backend.app.routers import auth, availability, class_schedules, classrooms, holidays, homework, notifications, parent, study_sessions, tenant
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from fastapi.responses import JSONResponse
from slowapi.errors import RateLimitExceeded

from backend.app.middleware import TenantResolutionMiddleware
from backend.app.routers import users
from backend.app.finance.router import router as finance_router
from backend.app.guidance.router import router as guidance_router
from backend.app.portal.router import router as portal_router

app = FastAPI(
    title="Dershane SaaS API",
    description="Multi-Tenant SaaS Dershane Yönetim Sistemi",
    version="1.0.0",
)

app.state.limiter = auth.limiter


@app.exception_handler(RateLimitExceeded)
async def rate_limited(request: Request, exc: RateLimitExceeded):
    return JSONResponse(status_code=429, content={"detail": "Çok fazla istek. Lütfen daha sonra tekrar deneyin."})


# 🛡️ Madde 18: GÜVENLİK HEADERS MIDDLEWARE
# Gelen her isteğin yanıtına güvenlik başlıkları ekler (Clickjacking, XSS vb. koruması)
@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-XSS-Protection"] = "1; mode=block"
    response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response

# 1. Önce Tenant Resolution Middleware'i ekle (İç katman)
app.add_middleware(TenantResolutionMiddleware)

# 2. CORS Middleware'i EN SON ekle (Dış katman - En önce çalışır)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Router Bağlantıları
app.include_router(auth.router)
app.include_router(users.router)
app.include_router(study_sessions.router)
app.include_router(availability.router)
app.include_router(holidays.router)
app.include_router(notifications.router)
app.include_router(classrooms.router)
app.include_router(class_schedules.router)
app.include_router(parent.router)
app.include_router(homework.router)
app.include_router(tenant.router)
app.include_router(finance_router)
app.include_router(guidance_router)
app.include_router(portal_router)

# 🧱 Root endpoint'ine test amaçlı kota koyduk (Dakikada en fazla 10 istek)
@app.get("/")
@auth.limiter.limit("10/minute")
async def root(request: Request): # NOT: slowapi'nin çalışması için 'request: Request' parametresi zorunludur!
    return {"status": "ok", "message": "Dershane SaaS API zırhlı bir şekilde çalışıyor."}