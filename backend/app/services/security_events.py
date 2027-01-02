"""What a manager must be able to reconstruct after an incident: who did it, whose account, when.

Rows hold fixed codes and person ids. Passwords, codes, network addresses, file names and note texts are never written.
"""
from datetime import datetime, time, timedelta

from fastapi import BackgroundTasks, HTTPException, Request
from sqlalchemy import or_, select, text
from sqlalchemy.orm import aliased
from starlette.background import BackgroundTask

from .. import database
from ..core.config import APP_TZ
from ..core.request_log import http_error
from ..models import NotificationType, User, UserRole
from ..models.security_event import SecurityEvent
from .notification_service import dispatch_notification

GROUPS = {
    "signin": {
        "password_failed": "Yanlış şifre girildi",
        "code_failed": "Yanlış doğrulama kodu girildi",
        "reset_failed": "Yanlış şifre yenileme kodu girildi",
        "account_attacked": "Bir hesapta art arda başarısız deneme",
        "many_attacked": "Çok sayıda hesapta başarısız deneme",
        "entered_after_failures": "Başarısız denemelerden sonra giriş yapıldı",
        "password_reset": "Şifre yenilendi",
        "second_step_on": "İki adımlı doğrulama açıldı",
        "second_step_off": "İki adımlı doğrulama kapatıldı",
        "second_step_removed": "İki adımlı doğrulama müdür tarafından sıfırlandı",
        "recovery_renewed": "Kurtarma kodları yenilendi",
        "sessions_closed": "Açık oturumlar kapatıldı",
        "login_code_given": "Müdür kişiye giriş kodu verdi",
    },
    "authority": {
        "role_changed": "Görev değişti",
        "staff_added": "Yeni personel veya müdür hesabı açıldı",
        "scope_changed": "Sorumlu olduğu öğrenciler değişti",
        "parent_linked": "Veli öğrenciye bağlandı",
        "parent_changed": "Velinin yetkileri değişti",
        "parent_unlinked": "Veli bağı kaldırıldı",
        "account_closed": "Hesap pasifleştirildi",
        "account_opened": "Hesap yeniden açıldı",
        "rule_on": "Müdürlere iki adımlı doğrulama zorunlu yapıldı",
        "rule_off": "Müdürlerde iki adımlı doğrulama zorunluluğu kaldırıldı",
        "mail_changed": "Kurumun e-posta hesabı değişti",
    },
    "data": {
        "students_downloaded": "Öğrenci listesi indirildi",
        "history_downloaded": "İşlem geçmişi indirildi",
        "payment_recorded": "Tahsilat kaydedildi",
        "payment_taken_back": "Tahsilat kaydı geri alındı",
        "paper_opened": "Öğrencinin belgesi açıldı",
        "data_copied": "Kişinin veri kopyası indirildi",
        "data_erased": "Kişinin verileri silindi",
    },
    "access": {
        "access_refused": "Yetkisi olmayan bir sayfa veya kayıt istendi",
        "other_institution": "Hesap başka bir kurumun adresinde kullanıldı",
        "file_refused": "Çalışabilen içerik taşıyan dosya reddedildi",
        "file_infected": "Zararlı dosya reddedildi",
        "stored_infected": "Kayıtlı bir dosyada zararlı içerik bulundu",
    },
}
TITLES = {kind: title for titles in GROUPS.values() for kind, title in titles.items()}
FAILURES = ("password_failed", "code_failed", "reset_failed")
ALARMS = {
    "account_attacked": "“{name}” hesabında 15 dakika içinde en az 5 kez yanlış şifre veya kod girildi. "
                        "Bu kişi kendisi denemediyse şifresini yenilesin.",
    "many_attacked": "15 dakika içinde en az 10 ayrı hesapta yanlış şifre veya kod girildi. Kurum Ayarları > Giriş "
                     "güvenliği sayfasındaki olayları inceleyin.",
    "entered_after_failures": "“{name}” hesabına, art arda başarısız denemelerden sonra giriş yapıldı. Giren bu kişi "
                              "değilse oturumlarını kapatın ve şifresini yenilemesini isteyin.",
    "other_institution": "“{name}” hesabının oturumu başka bir kurumun adresinde kullanıldı ve reddedildi.",
    "file_infected": "“{name}” hesabından yüklenen dosyada zararlı içerik bulundu. Dosya kaydedilmedi.",
    "stored_infected": "“{name}” kayıtlı bir dosyayı açmak istedi. Dosyada zararlı içerik bulundu ve açılmadı. "
                       "Dosyayı ödevden veya öğrencinin belgelerinden kaldırın.",
}
OF_ONE_ACCOUNT, OF_ACCOUNTS, KEPT = 5, 10, 20


class Refused(HTTPException):
    """A refusal that must leave an event behind. The row is written after the answer, see `refusal`."""

    def __init__(self, status, detail, kind, *, account: User | None = None):
        super().__init__(status, detail)
        self.kind, self.account = kind, account and (account.tenant_id, account.id)


def note(db, user, kind, subject=None, related=None, detail=None):
    """Add an event to the transaction of the operation itself, so neither exists without the other."""
    db.add(SecurityEvent(tenant_id=user.tenant_id, kind=kind, actor_id=user.id,
                         subject_id=subject, related_id=related, detail=detail))


async def refusal(request: Request, exc: HTTPException):
    """Answer an error, then record it when it matters. The refused request has already been rolled back.

    Writing after the answer also keeps its duration from telling whether an account exists.
    """
    response = await http_error(request, exc)
    signed_in = getattr(request.state, "account", None)
    if isinstance(exc, Refused):
        if exc.account:
            tenant_id, subject = exc.account
            response.background = BackgroundTask(report, tenant_id, exc.kind, subject=subject)
        elif signed_in:
            response.background = BackgroundTask(report, signed_in[0], exc.kind, actor=signed_in[1])
    elif exc.status_code == 403 and signed_in:
        response.background = BackgroundTask(report, signed_in[0], "access_refused", actor=signed_in[1],
                                             detail=request.scope["route"].path)
    return response


async def report(tenant_id, kind, actor=None, subject=None, detail=None):
    tasks = BackgroundTasks()
    async with database.AsyncSessionLocal() as db:
        await database.bind_tenant(db, tenant_id)
        # One at a time per institution. Otherwise parallel attempts could raise the same alarm twice or miss it.
        await db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:t, 0))"), {"t": f"security:{tenant_id}"})
        # A machine that keeps trying cannot fill the table. The alarm has been raised long before this limit.
        kept = await db.scalar(text("""
            SELECT count(*) FROM security_events WHERE tenant_id=:t AND kind=:kind
              AND actor_id IS NOT DISTINCT FROM :actor AND subject_id IS NOT DISTINCT FROM :subject
              AND created_at > clock_timestamp() - interval '15 minutes'
        """).bindparams(t=tenant_id, kind=kind, actor=actor, subject=subject))
        if kept >= KEPT:
            return
        db.add(SecurityEvent(tenant_id=tenant_id, kind=kind, actor_id=actor, subject_id=subject, detail=detail))
        await db.flush()
        if kind in FAILURES:
            own, accounts = await failures(db, tenant_id, subject, 15)
            if accounts >= OF_ACCOUNTS:
                await alarm(db, tasks, tenant_id, "many_attacked")
            elif own >= OF_ONE_ACCOUNT:
                await alarm(db, tasks, tenant_id, "account_attacked", subject)
        elif kind in ALARMS and not kept:
            await tell_managers(db, tasks, tenant_id, kind, actor)
        await db.commit()
    await tasks()


async def failures(db, tenant_id, account, minutes):
    """Failed attempts on this account, and the number of accounts with a failed attempt."""
    return (await db.execute(text("""
        SELECT count(*) FILTER (WHERE subject_id=:account), count(DISTINCT subject_id) FROM security_events
        WHERE tenant_id=:t AND kind = ANY(:kinds) AND created_at > clock_timestamp() - make_interval(mins => :minutes)
    """), dict(t=tenant_id, account=account, kinds=list(FAILURES), minutes=minutes))).one()


async def alarm(db, tasks, tenant_id, kind, subject=None):
    """At most one alarm of a kind per account in an hour. An alarm for the whole institution replaces the single ones."""
    if await db.scalar(text("""
        SELECT EXISTS (SELECT FROM security_events WHERE tenant_id=:t AND created_at > clock_timestamp() - interval '1 hour'
          AND (:covered AND kind='many_attacked' OR kind=:kind AND subject_id=:subject))
    """).bindparams(t=tenant_id, kind=kind, subject=subject, covered=kind != "entered_after_failures")):
        return
    db.add(SecurityEvent(tenant_id=tenant_id, kind=kind, subject_id=subject))
    await db.flush()
    await tell_managers(db, tasks, tenant_id, kind, subject)


async def tell_managers(db, tasks, tenant_id, kind, person):
    """In the application, on their phones and by e-mail when the institution has an account for it."""
    people = (await db.scalars(select(User).where(
        User.tenant_id == tenant_id, User.is_active.is_(True), User.is_deleted.is_(False),
        or_(User.role == UserRole.MUDUR, User.id == person)))).all()
    name = next((f"{one.first_name} {one.last_name}" for one in people if one.id == person), "Kapalı hesap")
    for one in people:
        # The owner of the account is told too, except about a refusal of their own action.
        if one.role == UserRole.MUDUR or kind in ("account_attacked", "entered_after_failures"):
            await dispatch_notification(
                db, tasks, tenant_id, one.id, "Güvenlik uyarısı", ALARMS[kind].format(name=name), NotificationType.SYSTEM,
                reference_type="security", send_email=one.role == UserRole.MUDUR, user_email=one.email)


async def entered(db, tasks, user):
    """Someone who guesses the password in the end looks like any other sign-in. The failed attempts give it away."""
    own, _ = await failures(db, user.tenant_id, user.id, 60)
    if own >= OF_ONE_ACCOUNT:
        await alarm(db, tasks, user.tenant_id, "entered_after_failures", user.id)


async def history(db, tenant_id, group=None, alarms=False, day=None):
    people = [aliased(User) for _ in range(3)]
    query = select(SecurityEvent, *people).where(SecurityEvent.tenant_id == tenant_id)
    for person, column in zip(people, (SecurityEvent.actor_id, SecurityEvent.subject_id, SecurityEvent.related_id)):
        query = query.outerjoin(person, (person.id == column) & (person.tenant_id == SecurityEvent.tenant_id))
    if group:
        query = query.where(SecurityEvent.kind.in_(GROUPS[group]))
    if alarms:
        query = query.where(SecurityEvent.kind.in_(ALARMS))
    if day:
        start = datetime.combine(day, time.min, APP_TZ)
        query = query.where(SecurityEvent.created_at >= start, SecurityEvent.created_at < start + timedelta(days=1))
    return (await db.execute(query.order_by(SecurityEvent.created_at.desc()).limit(100))).all()
