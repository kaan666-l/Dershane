from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from slowapi import Limiter
from slowapi.util import get_remote_address
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.jwt import create_access_token
from backend.app.database import bind_tenant, get_db_session
from backend.app.models import Tenant, User, UserRole
from backend.app.schemas import Token, UserLogin, UserRegister
from backend.app.security import hash_password, verify_password

limiter = Limiter(key_func=get_remote_address)
router = APIRouter(prefix="/auth", tags=["Auth"])


@router.post("/register", status_code=status.HTTP_201_CREATED)
@limiter.limit("5/minute")
async def register_tenant(
    request: Request, data: UserRegister, db: AsyncSession = Depends(get_db_session)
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


@router.post("/login", response_model=Token)
@limiter.limit("10/minute")
async def login(request: Request, data: UserLogin, db: AsyncSession = Depends(get_db_session)):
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
        user = await db.scalar(stmt)

    # Passlib performs its dummy verification for a missing or ambiguous account.
    valid = verify_password(user.password_hash if user else None, data.password)
    if user is None or not valid:
        raise HTTPException(401, "Giriş bilgileri hatalı. Gerekirse kurum kodunu da girin.")

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Kullanıcı hesabı pasif durumdadır.",
        )

    tenant = await db.get(Tenant, user.tenant_id)

    access_token = create_access_token(
        subject=str(user.id),
        tenant_id=str(user.tenant_id),
        role=user.role.value,
        session_version=user.session_version,
    )

    return Token(
        access_token=access_token,
        token_type="bearer",
        subdomain=tenant.subdomain if tenant else "",
    )


@router.get("/institutions")
@limiter.limit("30/minute")
async def search_institutions(
    request: Request, q: str = Query(min_length=1, max_length=100),
    db: AsyncSession = Depends(get_db_session),
):
    result = await db.execute(text("SELECT code, name FROM public.search_institutions(:prefix)"), {"prefix": q})
    return result.mappings().all()
