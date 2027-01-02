"""The list of payments and the count of the cash box.

A payment is never changed. A wrong one is taken back with an entry of the opposite sign. Every entry and every count
holds the same lock of the institution, so an entry belongs to exactly one count.
"""
from datetime import datetime
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import func, select, text
from sqlalchemy.orm import aliased

from ..core.config import APP_TZ
from ..models import User
from ..services.planning import full_name
from .models import CashCount, Contract, Installment, InstallmentStatus, Payment, PaymentMethod

NOTHING = Decimal("0.00")


async def hold(db, tenant_id):
    await db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:t, 0))"), {"t": f"cash:{tenant_id}"})


def today():
    return datetime.now(APP_TZ).date()


async def collect(db, user, installment, payload):
    """Returns False when this very request was carried out before. The caller holds the row lock of the instalment."""
    await hold(db, user.tenant_id)
    if payload.request_id:
        sent = await db.scalar(select(Payment.installment_id).where(
            Payment.tenant_id == user.tenant_id, Payment.request_id == payload.request_id))
        if sent == installment.id:
            return False
        if sent:
            raise HTTPException(409, "Bu işlem başka bir taksit için kaydedilmiş. Sayfayı yenileyin.")
    if installment.status == InstallmentStatus.PAID:
        raise HTTPException(409, "Bu taksit zaten tahsil edilmiş.")
    db.add(Payment(tenant_id=user.tenant_id, installment_id=installment.id, amount=installment.amount, paid_on=today(),
                   method=payload.payment_method.value, reference=payload.provider_ref or None, request_id=payload.request_id, actor_id=user.id))
    installment.status, installment.paid_at = InstallmentStatus.PAID, today()
    installment.payment_method, installment.payment_provider_ref = payload.payment_method, payload.provider_ref or None
    installment.approved_by_id = user.id
    await db.flush()
    return True


async def take_back(db, user, installment, payment_id, reason):
    """The caller holds the row lock of the instalment."""
    await hold(db, user.tenant_id)
    payment = await db.scalar(select(Payment).where(
        Payment.tenant_id == user.tenant_id, Payment.installment_id == installment.id, Payment.id == payment_id, Payment.amount > 0))
    if payment is None:
        raise HTTPException(404, "Tahsilat kaydı bulunamadı.")
    if await db.scalar(select(Payment.id).where(Payment.tenant_id == user.tenant_id, Payment.reverses_id == payment.id)):
        raise HTTPException(409, "Bu tahsilat zaten geri alınmış. Sayfayı yenileyin.")
    db.add(Payment(tenant_id=user.tenant_id, installment_id=installment.id, amount=-payment.amount, method=payment.method,
                   reference=payment.reference, paid_on=today(), reason=reason, reverses_id=payment.id, actor_id=user.id))
    installment.status = InstallmentStatus.UNPAID
    installment.paid_at = installment.payment_method = installment.payment_provider_ref = installment.approved_by_id = None
    await db.flush()


def shown(payment, first, last):
    return dict(id=payment.id, amount=payment.amount, method=payment.method, reference=payment.reference, paid_on=payment.paid_on,
                created_at=payment.created_at, reason=payment.reason, reverses_id=payment.reverses_id,
                actor=full_name(first, last) if first else None)


async def of_installments(db, tenant_id):
    """{instalment: its entries, oldest first}"""
    found = {}
    for payment, first, last in await db.execute(
            select(Payment, User.first_name, User.last_name).outerjoin(User, Payment.actor_id == User.id)
            .where(Payment.tenant_id == tenant_id).order_by(Payment.position)):
        found.setdefault(payment.installment_id, []).append(shown(payment, first, last))
    return found


async def entries(db, tenant_id, after, through=None):
    student, actor = aliased(User), aliased(User)
    query = (select(Payment, actor.first_name, actor.last_name, Installment.installment_number, student.first_name, student.last_name)
             .join(Installment, Payment.installment_id == Installment.id).join(Contract, Installment.contract_id == Contract.id)
             .join(student, Contract.student_id == student.id).outerjoin(actor, Payment.actor_id == actor.id)
             .where(Payment.tenant_id == tenant_id, Payment.position > after).order_by(Payment.position))
    if through is not None:
        query = query.where(Payment.position <= through)
    return [dict(shown(payment, first, last), installment_number=number, student=full_name(name, surname))
            for payment, first, last, number, name, surname in await db.execute(query)]


async def latest(db, tenant_id):
    return await db.scalar(select(CashCount).where(CashCount.tenant_id == tenant_id).order_by(CashCount.number.desc()).limit(1))


async def standing(db, tenant_id, count):
    """What the box and the other ways of payment should show now, since this count."""
    sums = {method: (taken or NOTHING, back or NOTHING) for method, taken, back in await db.execute(
        select(Payment.method, func.sum(Payment.amount).filter(Payment.amount > 0), func.sum(-Payment.amount).filter(Payment.amount < 0))
        .where(Payment.tenant_id == tenant_id, Payment.position > count.through).group_by(Payment.method))}

    def total(method):
        return sums.get(method.value, (NOTHING, NOTHING))

    opening, (cash_in, cash_out) = count.counted - count.handed_over, total(PaymentMethod.CASH)
    (sent, sent_back), (signed, signed_back) = total(PaymentMethod.BANK_TRANSFER), total(PaymentMethod.PROMISSORY_NOTE)
    return dict(opening=opening, cash_in=cash_in, cash_out=cash_out, expected=opening + cash_in - cash_out,
                transfers=sent - sent_back, notes=signed - signed_back)


async def close(db, user, payload):
    """Count the box. The first count only says how much money is there, earlier payments are not part of it."""
    await hold(db, user.tenant_id)
    before = await latest(db, user.tenant_id)
    if payload.previous != (before.number if before else 0):
        raise HTTPException(409, "Kasa bu sırada başka bir ekrandan sayıldı. Sayfayı yenileyin.")
    if payload.handed_over > payload.counted:
        raise HTTPException(400, "Teslim edilen para sayılan paradan fazla olamaz.")
    through = await db.scalar(select(func.max(Payment.position)).where(Payment.tenant_id == user.tenant_id)) or 0
    if before:
        now = await standing(db, user.tenant_id, before)
        through = max(through, before.through)  # Records of a student may have been erased since.
        if payload.expected != now["expected"]:
            raise HTTPException(409, "Bu sırada tahsilat kaydı değişti. Sayfayı yenileyip kasayı yeniden karşılaştırın.")
    else:
        now = dict(opening=payload.counted, cash_in=NOTHING, cash_out=NOTHING, expected=payload.counted, transfers=NOTHING, notes=NOTHING)
    if payload.counted != now.pop("expected") and not payload.explanation:
        raise HTTPException(400, "Kasadaki farkın nedenini yazın.")
    count = CashCount(tenant_id=user.tenant_id, number=payload.previous + 1, through=through, counted=payload.counted,
                      handed_over=payload.handed_over, explanation=payload.explanation or None, actor_id=user.id, **now)
    db.add(count)
    await db.flush()
    return count


async def counts(db, tenant_id, limit, number=None):
    """The newest counts, or one of them."""
    query = (select(CashCount, User.first_name, User.last_name).join(User, CashCount.actor_id == User.id)
             .where(CashCount.tenant_id == tenant_id).order_by(CashCount.number.desc()).limit(limit))
    if number is not None:
        query = query.where(CashCount.number == number)
    return [dict(number=count.number, created_at=count.created_at, opening=count.opening, cash_in=count.cash_in, cash_out=count.cash_out,
                 expected=count.expected, counted=count.counted, handed_over=count.handed_over, left=count.counted - count.handed_over,
                 difference=count.counted - count.expected, transfers=count.transfers, notes=count.notes,
                 explanation=count.explanation, actor=full_name(first, last))
            for count, first, last in await db.execute(query)]


async def of_count(db, tenant_id, number):
    """The entries that one count covers."""
    through = dict((await db.execute(select(CashCount.number, CashCount.through).where(
        CashCount.tenant_id == tenant_id, CashCount.number.in_((number - 1, number))))).all())
    if number not in through:
        raise HTTPException(404, "Kasa sayımı bulunamadı.")
    return await entries(db, tenant_id, through[number - 1], through[number]) if number > 1 else []
