from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from backend.app.database import get_db_session
from backend.app.dependencies import require_roles
from backend.app.models import User, UserRole
from backend.app.routers.parent import require_child
from .models import Contract, Installment, InstallmentStatus, PaymentMethod
from .schemas import ContractCreate, ContractResponse, ManualPaymentRequest
from .services import FinanceService

router = APIRouter(prefix="/api/v1/finance", tags=["Finance & Payments"])
manager = require_roles([UserRole.MUDUR])


def contracts_for(tenant_id):
    return select(Contract).where(
        Contract.tenant_id == tenant_id, Contract.is_deleted.is_(False),
    ).options(selectinload(Contract.installments.and_(
        Installment.tenant_id == tenant_id, Installment.is_deleted.is_(False),
    )))


@router.get("/contracts", response_model=list[ContractResponse])
async def list_contracts(user: User = Depends(manager), db: AsyncSession = Depends(get_db_session)):
    return (await db.scalars(contracts_for(user.tenant_id).order_by(Contract.created_at.desc()))).all()


@router.post("/contracts", response_model=ContractResponse, status_code=201)
async def create_contract(payload: ContractCreate, user: User = Depends(manager),
                          db: AsyncSession = Depends(get_db_session)):
    student = await db.scalar(select(User.id).where(
        User.tenant_id == user.tenant_id, User.id == payload.student_id,
        User.role == UserRole.OGRENCI, User.is_active.is_(True), User.is_deleted.is_(False),
    ))
    if not student:
        raise HTTPException(404, "Aktif öğrenci bulunamadı.")
    contract = await FinanceService.create_contract_with_installments(
        db=db, tenant_id=user.tenant_id, **payload.model_dump(),
    )
    return await db.scalar(contracts_for(user.tenant_id).where(Contract.id == contract.id))


def installments_for(tenant_id, installment_id):
    return select(Installment, Contract.student_id).join(Contract).where(
        Installment.id == installment_id, Installment.tenant_id == tenant_id,
        Contract.tenant_id == tenant_id, Contract.is_deleted.is_(False), Installment.is_deleted.is_(False),
    )


@router.post("/pay-installment/{installment_id}")
async def pay_installment(
    installment_id: UUID, db: AsyncSession = Depends(get_db_session),
    user: User = Depends(require_roles([UserRole.MUDUR, UserRole.OGRENCI, UserRole.VELI])),
):
    row = (await db.execute(installments_for(user.tenant_id, installment_id))).one_or_none()
    if not row:
        raise HTTPException(404, "Taksit bulunamadı.")
    if user.role == UserRole.OGRENCI and user.id != row.student_id:
        raise HTTPException(403, "Bu taksite erişemezsiniz.")
    if user.role == UserRole.VELI:
        await require_child(db, user, row.student_id)
    raise HTTPException(503, "Çevrim içi ödeme devre dışı.")


@router.post("/installments/{installment_id}/manual-pay")
async def manual_pay_installment(
    installment_id: UUID, payload: ManualPaymentRequest,
    user: User = Depends(manager), db: AsyncSession = Depends(get_db_session),
):
    if payload.payment_method == PaymentMethod.CREDIT_CARD:
        raise HTTPException(400, "Kart ödemesi elle kaydedilemez.")
    installment = await db.scalar(installments_for(user.tenant_id, installment_id).with_for_update(of=Installment))
    if not installment:
        raise HTTPException(404, "Taksit bulunamadı.")
    if installment.status == InstallmentStatus.PAID:
        raise HTTPException(409, "Bu taksit zaten tahsil edilmiş.")
    await FinanceService.mark_installment_as_paid(
        db, installment, approved_by_id=user.id, **payload.model_dump(),
    )
    return {"status": "success", "message": "Tahsilat kaydedildi.", "installment_id": installment.id}


@router.post("/webhook/payment-callback")
async def payment_webhook():
    raise HTTPException(503, "Ödeme sağlayıcısı bildirimleri devre dışı.")
