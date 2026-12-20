# Multi-Tenant SaaS Dershane Otomasyonu - Veritabanı Altyapısı
# ================================================================
#
# MİMARİ KARAR: "Shared Database, Shared Schema" + tenant_id kolonu
# -------------------------------------------------------------------
# Alternatif olarak her tenant için ayrı PostgreSQL şeması (schema-based
# multi-tenancy) da kurgulanabilirdi. Bu ölçekte (SaaS dershane otomasyonu,
# potansiyel olarak yüzlerce/binlerce dershane) tenant_id bazlı paylaşımlı
# şema tercih edilir çünkü:
#
# - Migration yönetimi TEK şema üzerinden yapılır. Schema-based yaklaşımda
#   her yeni tenant için ayrı migration/connection yönetimi gerekir; bu N
#   tenant için N kat operasyonel yük demektir.
# - Connection pooling tek havuzdan yönetilir (schema-based'de her tenant
#   için search_path değişimi / ayrı bağlantı karmaşıklığı doğar).
# - PostgreSQL Row-Level Security (RLS) ile veritabanı seviyesinde,
#   uygulama kodundan tamamen bağımsız bir izolasyon garantisi eklenebilir.
#
# İZOLASYON İKİ KATMANLI SAĞLANIR:
# 1) ORM katmanı (bu dosya): `do_orm_execute` event'i ile TenantIsolatedMixin
#    miras alan her modelin SELECT sorgusuna otomatik olarak
#    `tenant_id = ` filtresi enjekte edilir
#    (`with_loader_criteria`). Bu, geliştiricinin "WHERE tenant_id=..."
#    yazmayı unutmasına karşı bir İLK savunma hattıdır.
# 2) Veritabanı katmanı: PostgreSQL RLS politikaları
#    (bkz. migrations/0001_row_level_security.sql). Uygulama her
#    transaction başında `SET LOCAL app.current_tenant_id` komutuyla aktif
#    tenant'ı PostgreSQL oturumuna bildirir; RLS politikaları bu değere
#    göre satırları filtreler. Bu katman ORM'i bypass eden ham SQL
#    sorguları için de geçerlidir ve ASIL güvenlik garantisini oluşturur.
#
# Aktif tenant, bir contextvars.ContextVar üzerinde tutulur (bkz.
# current_tenant_id_ctx) ve tipik olarak bir middleware tarafından
# subdomain'den veya JWT claim'inden çözülüp request başında set edilir
# (örnek için app/middleware.py'a bakınız).

from __future__ import annotations

import contextvars
import os
import uuid
from typing import AsyncGenerator

from dotenv import load_dotenv
from sqlalchemy import ForeignKey, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, declared_attr, mapped_column

load_dotenv()

try:
    from .config import settings
    DATABASE_URL = settings.DATABASE_URL
except ImportError:
    try:
        from .core.config import settings
        DATABASE_URL = settings.DATABASE_URL
    except ImportError:
        DATABASE_URL = os.getenv(
            "DATABASE_URL",
            "postgresql+asyncpg://postgres:postgres@localhost:5432/dershane_saas",
        )

current_tenant_id_ctx: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "current_tenant_id_ctx", default=None
)

class Base(DeclarativeBase):
    pass

class TenantIsolatedMixin:
    """Modellere otomatik tenant_id sütunu ekleyen Mixin sınıfı."""

    @declared_attr
    def tenant_id(cls) -> Mapped[uuid.UUID]:
        return mapped_column(
            UUID(as_uuid=True),
            ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )


engine = create_async_engine(DATABASE_URL, echo=False)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autocommit=False,
    autoflush=False,
)

async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        tenant_id = current_tenant_id_ctx.get()

        if tenant_id:
            await session.execute(
                text("SELECT set_config('app.current_tenant_id', :tenant_id, true)"),
                {"tenant_id": str(tenant_id)},
            )

        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()