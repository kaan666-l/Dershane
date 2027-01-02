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
import uuid
from typing import AsyncGenerator

from dotenv import load_dotenv
from fastapi import Depends
from sqlalchemy import ForeignKey, event, inspect, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, declared_attr, mapped_column, with_loader_criteria

load_dotenv()

from .config import settings

DATABASE_URL = settings.DATABASE_URL

current_tenant_id_ctx: contextvars.ContextVar[uuid.UUID | str | None] = contextvars.ContextVar(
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


engine = create_async_engine(DATABASE_URL, echo=False, hide_parameters=True)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autocommit=False,
    autoflush=False,
)

@event.listens_for(Session, "after_begin")
def set_transaction_tenant(session, transaction, connection):
    """SET LOCAL expires on commit, including commits made inside a route."""
    tenant = session.info.get("request_tenant")
    if not transaction.nested:
        connection.execute(text("SELECT set_config('app.current_tenant_id', :tenant, true)"),
                           {"tenant": str(tenant) if tenant is not None else ""})


@event.listens_for(Session, "do_orm_execute")
def scope_request_queries(state):
    tenant = state.session.info.get("request_tenant")
    if tenant is None or not (state.is_select or state.is_update or state.is_delete):
        return
    if not state.is_orm_statement:
        return
    state.statement = state.statement.options(with_loader_criteria(
        TenantIsolatedMixin, lambda model: model.tenant_id == tenant, include_aliases=True,
    ))


@event.listens_for(Session, "before_flush")
def validate_request_writes(session, flush_context, instances):
    tenant = session.info.get("request_tenant")
    if tenant is None:
        return
    for row in session.new | session.dirty | session.deleted:
        if not isinstance(row, Base) or not hasattr(type(row), "tenant_id"):
            continue
        if row.tenant_id != tenant or (row not in session.new and inspect(row).attrs.tenant_id.history.has_changes()):
            raise ValueError("Kurum dışı kayıt değiştirilemez.")


async def bind_tenant(db: AsyncSession, tenant_id: uuid.UUID) -> None:
    """Pin one tenant to this session, including an already open login transaction."""
    existing = db.info.get("request_tenant")
    if existing is not None and existing != tenant_id:
        raise ValueError("Kurum bağlamı değiştirilemez.")
    if existing is None:
        db.info["request_tenant"] = tenant_id
        if db.in_transaction():
            await db.execute(text("SELECT set_config('app.current_tenant_id', :tenant, true)"),
                             {"tenant": str(tenant_id)})


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        tenant = current_tenant_id_ctx.get()
        if tenant is not None:
            session.info["request_tenant"] = uuid.UUID(str(tenant))
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


# The scope makes FastAPI commit before the answer is sent. With the default one a client could use a new session before
# it was stored, and a commit that failed had already been answered with success. Use this name, never Depends() again.
SESSION = Depends(get_db_session, scope="function")
