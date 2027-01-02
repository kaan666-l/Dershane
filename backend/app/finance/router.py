from datetime import datetime
from uuid import UUID

from ..core.config import APP_TZ
from ..schemas.institution import Finance
from ..models import Tenant

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from backend.app.database import SESSION
from backend.app.dependencies import require_roles
from backend.app.models import User, UserRole
from backend.app.routers.parent import require_child
from .models import Contract, Installment, InstallmentStatus, PaymentMethod
from backend.app.schemas.responses import Problem, errors
from backend.app.services.security_events import note
from . import cash
from .schemas import (
    CashClose, CashCountView, CashDay, CashEntry, ContractCreate, ContractResponse, ManagerContract, ManualPaymentRequest, PaymentRecorded, TakeBack,
)
from .services import FinanceService

router = APIRouter(prefix="/api/v1/finance", tags=["Finance & Payments"])
manager = require_roles([UserRole.MUDUR])


def contracts_for(tenant_id):
    return select(Contract).where(
        Contract.tenant_id == tenant_id, Contract.is_deleted.is_(False),
    ).options(selectinload(Contract.installments.and_(
        Installment.tenant_id == tenant_id, Installment.is_deleted.is_(False),
    )))


@router.get("/contracts", response_model=list[ManagerContract], responses=errors(401, 403))
async def list_contracts(user: User = Depends(manager), db: AsyncSession = SESSION):
    tenant = await db.get(Tenant, user.tenant_id)
    info = Finance(**tenant.preferences.get("finance", {}))
    info.title = info.title or tenant.name
    info.billing_address = info.billing_address or tenant.preferences.get("identity", {}).get("address", "")
    today = datetime.now(APP_TZ).date()
    contracts = await db.scalars(contracts_for(user.tenant_id).order_by(Contract.created_at.desc()))
    payments = await cash.of_installments(db, user.tenant_id)
    result = []
    for contract in contracts:
        view = ContractResponse.model_validate(contract)
        for item in view.installments:
            item.due_soon = item.status == InstallmentStatus.UNPAID and 0 <= (item.due_date - today).days <= info.reminder_days
        rows = [dict(item.model_dump(), payments=payments.get(item.id, [])) for item in view.installments]
        result.append(ManagerContract(**view.model_dump(exclude={"installments"}), installments=rows, issuer=info))
    return result


@router.post("/contracts", response_model=ContractResponse, status_code=201, responses=errors(401, 403, 404))
async def create_contract(payload: ContractCreate, user: User = Depends(manager),
                          db: AsyncSession = SESSION):
    student = await db.scalar(select(User.id).where(
        User.tenant_id == user.tenant_id, User.id == payload.student_id,
        User.role == UserRole.OGRENCI, User.is_active.is_(True), User.is_deleted.is_(False),
    ))
    if not student:
        raise HTTPException(404, "Aktif öğrenci bulunamadı.")
    contract = await FinanceService.create_contract_with_installments(
        db=db, tenant_id=user.tenant_id, **payload.model_dump(),
    )
    await db.commit()
    return await db.scalar(contracts_for(user.tenant_id).where(Contract.id == contract.id))


def installments_for(tenant_id, installment_id):
    return select(Installment, Contract.student_id).join(Contract).where(
        Installment.id == installment_id, Installment.tenant_id == tenant_id,
        Contract.tenant_id == tenant_id, Contract.is_deleted.is_(False), Installment.is_deleted.is_(False),
    )


async def held(db, tenant_id, installment_id):
    row = (await db.execute(installments_for(tenant_id, installment_id).with_for_update(of=Installment))).one_or_none()
    if not row:
        raise HTTPException(404, "Taksit bulunamadı.")
    return row


# Online payment is closed. 503 is the declared status, so the documentation never shows a success.
@router.post("/pay-installment/{installment_id}", response_model=Problem, status_code=503,
             response_description="Çevrim içi ödeme devre dışı", responses=errors(401, 403, 404))
async def pay_installment(
    installment_id: UUID, db: AsyncSession = SESSION,
    user: User = Depends(require_roles([UserRole.MUDUR, UserRole.OGRENCI, UserRole.VELI])),
):
    row = (await db.execute(installments_for(user.tenant_id, installment_id))).one_or_none()
    if not row:
        raise HTTPException(404, "Taksit bulunamadı.")
    if user.role == UserRole.OGRENCI and user.id != row.student_id:
        raise HTTPException(403, "Bu taksite erişemezsiniz.")
    if user.role == UserRole.VELI:
        await require_child(db, user, row.student_id, money=True)
    raise HTTPException(503, "Çevrim içi ödeme devre dışı.")


@router.post("/installments/{installment_id}/manual-pay", response_model=PaymentRecorded,
             responses=errors(400, 401, 403, 404, 409))
async def manual_pay_installment(
    installment_id: UUID, payload: ManualPaymentRequest,
    user: User = Depends(manager), db: AsyncSession = SESSION,
):
    if payload.payment_method == PaymentMethod.CREDIT_CARD:
        raise HTTPException(400, "Kart ödemesi elle kaydedilemez.")
    installment, student_id = await held(db, user.tenant_id, installment_id)
    if await cash.collect(db, user, installment, payload):
        note(db, user, "payment_recorded", student_id)
        await db.commit()
    return {"status": "success", "message": "Tahsilat kaydedildi.", "installment_id": installment.id}


@router.post("/installments/{installment_id}/take-back", response_model=PaymentRecorded, responses=errors(401, 403, 404, 409))
async def take_back_payment(installment_id: UUID, payload: TakeBack, user: User = Depends(manager), db: AsyncSession = SESSION):
    """Correct a wrong payment with an entry of the opposite sign. The instalment can be collected again afterwards."""
    installment, student_id = await held(db, user.tenant_id, installment_id)
    await cash.take_back(db, user, installment, payload.payment_id, payload.reason)
    note(db, user, "payment_taken_back", student_id)
    await db.commit()
    return {"status": "success", "message": "Tahsilat geri alındı.", "installment_id": installment.id}


@router.get("/cash", response_model=CashDay, responses=errors(401, 403))
async def cash_day(user: User = Depends(manager), db: AsyncSession = SESSION):
    """Everything recorded since the last count of the cash box."""
    last = await cash.latest(db, user.tenant_id)
    if last is None:
        return {}
    return dict(last=(await cash.counts(db, user.tenant_id, 1, last.number))[0], standing=await cash.standing(db, user.tenant_id, last),
                entries=await cash.entries(db, user.tenant_id, last.through))


@router.get("/cash/counts", response_model=list[CashCountView], responses=errors(401, 403))
async def cash_counts(user: User = Depends(manager), db: AsyncSession = SESSION):
    return await cash.counts(db, user.tenant_id, 100)


@router.post("/cash/counts", response_model=CashCountView, status_code=201, responses=errors(400, 401, 403, 409))
async def count_cash(payload: CashClose, user: User = Depends(manager), db: AsyncSession = SESSION):
    count = await cash.close(db, user, payload)
    view, = await cash.counts(db, user.tenant_id, 1, count.number)
    await db.commit()
    return view


@router.get("/cash/counts/{count_number}", response_model=list[CashEntry], responses=errors(401, 403, 404))
async def cash_count_entries(count_number: int, user: User = Depends(manager), db: AsyncSession = SESSION):
    return await cash.of_count(db, user.tenant_id, count_number)


@router.post("/webhook/payment-callback", response_model=Problem, status_code=503,
             response_description="Ödeme sağlayıcısı bildirimleri devre dışı")
async def payment_webhook():
    raise HTTPException(503, "Ödeme sağlayıcısı bildirimleri devre dışı.")
