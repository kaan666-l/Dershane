from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload
from uuid import UUID
from backend.app.database import get_db_session
from backend.app.finance.schemas import (
    ContractCreate, 
    ContractResponse, 
    PaymentWebhookPayload, 
    InstallmentResponse, 
    ManualPaymentRequest
)
from backend.app.finance.services import FinanceService
from backend.app.finance.models import Contract
from backend.app.dependencies import get_current_user

router = APIRouter(prefix="/api/v1/finance", tags=["Finance & Payments"])

@router.post("/contracts", response_model=ContractResponse, status_code=status.HTTP_201_CREATED)
async def create_contract(
    payload: ContractCreate,
    db: AsyncSession = Depends(get_db_session),
    current_user = Depends(get_current_user)
):
    """Öğrenci için sözleşme oluşturur ve otomatik taksit planını türetir."""
    try:
        tenant_id = getattr(current_user, "tenant_id", "default_tenant")
        
        # 1. Sözleşme ve taksitleri servis üzerinden oluşturuyoruz
        contract = await FinanceService.create_contract_with_installments(
            db=db,
            tenant_id=tenant_id,
            student_id=payload.student_id,
            total_amount=payload.total_amount,
            installment_count=payload.installment_count,
            first_due_date=payload.first_due_date
        )
        
        # 2. Oluşan sözleşmeyi taksitleriyle birlikte async olarak tekrar sorgulayıp yüklüyoruz
        result = await db.execute(
            select(Contract)
            .options(selectinload(Contract.installments))
            .where(Contract.id == contract.id)
        )
        loaded_contract = result.scalars().first()
        
        return loaded_contract
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@router.post("/pay-installment/{installment_id}")
async def pay_installment(
    installment_id: UUID,
    db: AsyncSession = Depends(get_db_session),
    current_user = Depends(get_current_user)
):
    """Seçilen taksit için Iyzico/PayTR ödeme token'ı ve Iframe URL'si üretir."""
    try:
        payment_data = await FinanceService.initiate_payment(db=db, installment_id=installment_id)
        return {"status": "success", "data": payment_data}
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/installments/{installment_id}/manual-pay")
async def manual_pay_installment(
    installment_id: UUID,
    payload: ManualPaymentRequest,
    db: AsyncSession = Depends(get_db_session),
    current_user = Depends(get_current_user)
):
    """Muhasebe tarafından elden (nakit), havale/EFT veya senet ile yapılan ödemeyi sisteme işler."""
    try:
        updated_installment = await FinanceService.mark_installment_as_paid(
            db=db,
            installment_id=installment_id,
            provider_ref=payload.provider_ref,
            payment_method=payload.payment_method,
            approved_by_id=current_user.id
        )
        return {
            "status": "success", 
            "message": f"Taksit #{updated_installment.installment_number} ({payload.payment_method.value}) olarak başarıyla tahsil edildi.",
            "installment_id": updated_installment.id
        }
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/webhook/payment-callback")
async def payment_webhook(
    payload: PaymentWebhookPayload,
    db: AsyncSession = Depends(get_db_session)
):
    """Ödeme sağlayıcısından (Iyzico/PayTR) gelen callback sonucunu işler ve taksiti kapatır."""
    if payload.status != "SUCCESS":
        raise HTTPException(status_code=400, detail="Ödeme başarısız veya onaylanmadı.")
    
    try:
        updated_installment = await FinanceService.mark_installment_as_paid(
            db=db,
            installment_id=payload.installment_id,
            provider_ref=payload.provider_ref
        )
        return {"status": "success", "message": f"Taksit #{updated_installment.installment_number} ödendi olarak işaretlendi."}
    except ValueError as ve:
        raise HTTPException(status_code=404, detail=str(ve))