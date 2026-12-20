from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.jwt import create_access_token
from backend.app.database import current_tenant_id_ctx, get_db_session
from backend.app.models import Tenant, User, UserRole
from backend.app.schemas import Token, UserLogin, UserRegister
from backend.app.security import hash_password, verify_password

router = APIRouter(prefix="/auth", tags=["Auth"])


@router.post("/register", status_code=status.HTTP_201_CREATED)
async def register_tenant(
    data: UserRegister, db: AsyncSession = Depends(get_db_session)
):
    # Subdomain benzersizlik kontrolü
    existing = await db.execute(
        select(Tenant).where(
            Tenant.subdomain == data.subdomain.lower().strip()
        )
    )
    if existing.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Bu subdomain başka bir dershane tarafından kullanılıyor.",
        )

    # 1. Yeni Tenant oluştur
    new_tenant = Tenant(
        name=data.tenant_name, subdomain=data.subdomain.lower().strip()
    )
    db.add(new_tenant)
    await db.flush()  # Tenant ID üretimi için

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
async def login(data: UserLogin, db: AsyncSession = Depends(get_db_session)):
    tenant_id = current_tenant_id_ctx.get()
    
    # The login route runs before a verified tenant context exists.
    stmt = select(User).join(Tenant, Tenant.id == User.tenant_id).where(
        User.email == data.email.strip().lower(), User.is_deleted.is_(False),
        Tenant.is_active.is_(True), Tenant.is_deleted.is_(False),
    )
    if tenant_id:
        stmt = stmt.where(User.tenant_id == tenant_id)
    if data.subdomain:
        stmt = stmt.where(Tenant.subdomain == data.subdomain.strip().lower())
    matches = (await db.scalars(stmt.limit(2))).all()
    if len(matches) > 1:
        raise HTTPException(400, "Giriş için kurum kodunu da belirtin.")
    user = matches[0] if matches else None

    if not user or not verify_password(user.password_hash, data.password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="E-posta veya şifre hatalı.",
        )

    # 2. Eğer context'te tenant yoksa (Localhost testlerinde vb.), kullanıcının kendi tenant_id'sini baz al
    if not tenant_id:
        tenant_id = user.tenant_id

    if not tenant_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Giriş yapabilmek için ilgili dershane subdomain'i üzerinden istek atmalısınız.",
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Kullanıcı hesabı pasif durumdadır.",
        )

    tenant = await db.get(Tenant, tenant_id)

    access_token = create_access_token(
        subject=str(user.id),
        tenant_id=str(user.tenant_id),
        role=user.role.value,
    )

    return Token(
        access_token=access_token,
        token_type="bearer",
        subdomain=tenant.subdomain if tenant else "",
    )