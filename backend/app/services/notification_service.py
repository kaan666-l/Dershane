"""
Bildirim Servisi (`app/services/notification_service.py`)
================================================================
Bildirim oluşturma ve Multi-Tenant (Kurum bazlı) e-posta & push gönderimi.
Clean Architecture prensiplerine uygun, ayrıştırılmış modüler yapı.
"""

import asyncio
import ipaddress
import logging
import os
import re
import socket
import ssl
import uuid
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formataddr
from typing import Optional

import aiosmtplib
from dotenv import load_dotenv
from fastapi import BackgroundTasks, HTTPException
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app import database
from backend.app.models.delivery import Delivery
from backend.app.models.notification import Notification, NotificationType
from backend.app.models.user import Tenant

from backend.app.services.push_service import send_push_notification
from backend.app.models.device_token import DeviceToken

# .env dosyasındaki değişkenleri sisteme yükle
load_dotenv()

logger = logging.getLogger(__name__)
KEPT_DAYS = 90


# --- 1. YARDIMCI VERİ SINIFLARI (DTOs) ---

@dataclass(repr=False)
class SmtpConfig:
    """SMTP yapılandırma ayarlarını taşıyan veri sınıfı (Data Transfer Object)."""
    host: str
    port: int
    username: str
    password: str
    from_email: str
    sender: str = ""
    reply_to: str | None = None
    custom: bool = False


async def validate_server(host, port):
    invalid = HTTPException(422, "Yalnızca genel erişime açık bir posta sunucusu ve 465 veya 587 bağlantısı kullanın.")
    if (port not in (465, 587) or not host or len(host) > 253
            or not re.fullmatch(r"(?:[A-Za-z0-9][A-Za-z0-9-]{0,62}\.)+[A-Za-z][A-Za-z0-9-]{1,62}", host)
            or host.lower().endswith((".local", ".localhost", ".internal"))):
        raise invalid
    try:
        addresses = await asyncio.wait_for(asyncio.get_running_loop().getaddrinfo(
            host, port, type=socket.SOCK_STREAM), timeout=5)
    except (OSError, TimeoutError, UnicodeError):
        raise HTTPException(422, "Posta sunucusu bulunamadı. Adresi kontrol edin.") from None
    if not addresses:
        raise invalid
    for *_, address in addresses:
        ip = ipaddress.ip_address(address[0])
        if not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_loopback or ip.is_link_local:
            raise invalid
    return addresses


# --- 2. YARDIMCI (PRIVATE) FONKSİYONLAR ---

def smtp_config(tenant: Tenant | None) -> Optional[SmtpConfig]:
    """Only use the system credentials with the system SMTP host."""
    custom = tenant and any((tenant.smtp_server, tenant.smtp_port, tenant.smtp_username,
                             tenant.smtp_password, tenant.smtp_from_email))
    if custom:
        if not (tenant.smtp_server and tenant.smtp_username and tenant.smtp_password):
            return None
        return SmtpConfig(tenant.smtp_server, tenant.smtp_port or 587, tenant.smtp_username,
                          tenant.smtp_password, tenant.smtp_from_email or tenant.smtp_username,
                          tenant.preferences.get("sender") or tenant.name, custom=True)

    config = system_smtp_config()
    if tenant and config:
        config.sender = tenant.name
        config.reply_to = tenant.preferences.get("identity", {}).get("contact")
    return config


def system_smtp_config() -> Optional[SmtpConfig]:
    username = os.getenv("MAIL_USERNAME")
    password = os.getenv("MAIL_PASSWORD")
    if not username or not password:
        return None  # E-posta göndermek için yeterli yetki yok

    try:
        port = int(os.getenv("MAIL_PORT", "587"))
    except ValueError:
        return None
    if not 1 <= port <= 65535:
        return None
    return SmtpConfig(
        host=os.getenv("MAIL_SERVER", "smtp.gmail.com"),
        port=port,
        username=username,
        password=password,
        from_email=os.getenv("MAIL_FROM", username)
    )


async def _send_real_email(email: str, subject: str, message: str, config: SmtpConfig) -> str | None:
    sock = None
    try:
        msg = EmailMessage()
        msg["From"] = formataddr((config.sender, config.from_email))
        if config.reply_to:
            msg["Reply-To"] = config.reply_to
        msg["To"] = email
        msg["Subject"] = subject
        msg.set_content(message)
        if config.custom:
            # Pin the vetted address while retaining the DNS name for certificate verification.
            addresses = await validate_server(config.host, config.port)
            family, kind, proto, _, address = min(addresses, key=lambda a: a[0] != socket.AF_INET)
            sock = socket.socket(family, kind, proto)
            sock.setblocking(False)
            await asyncio.wait_for(asyncio.get_running_loop().sock_connect(sock, address), 8)
        await aiosmtplib.send(
            msg, hostname=config.host, port=None if sock else config.port, sock=sock, timeout=12,
            username=config.username, password=config.password, validate_certs=True,
            use_tls=config.port == 465, start_tls=config.port != 465,
        )
    except aiosmtplib.SMTPAuthenticationError:
        return "Giriş reddedildi. Normal parolanız yerine uygulama şifresini kullanın ve gönderim iznini kontrol edin."
    except aiosmtplib.SMTPRecipientsRefused:
        return "Alıcının adresi kabul edilmedi. Kişinin e-posta adresini kontrol edin."
    except HTTPException as exc:
        return exc.detail
    except Exception as exc:
        # The initial TLS handshake can be wrapped in SMTPConnectError.
        if isinstance(exc, ssl.SSLCertVerificationError) or isinstance(exc.__cause__, ssl.SSLCertVerificationError):
            return "Posta sunucusunun sertifikası doğrulanamadı. Sunucu adresini ve sağlayıcının ayarlarını kontrol edin."
        logger.error("E-posta gönderimi başarısız oldu.")
        return "E-posta gönderilemedi. Bağlantı ayarlarını ve gönderim iznini kontrol edin."
    finally:
        if sock:
            sock.close()
    return None


def push_open(tenant: Tenant | None) -> bool:
    """Texts and device addresses go to a company abroad. Nothing is sent until the institution has settled that."""
    return bool(tenant) and tenant.preferences.get("data", {}).get("push") == "contract"


async def deliver_mail(tenant_id, user_id, address, title, message, config):
    await keep(tenant_id, user_id, "mail", title, await _send_real_email(address, title, message, config))


async def deliver_push(tenant_id, user_id, tokens, title, message, data):
    await keep(tenant_id, user_id, "push", title, await send_push_notification(tokens, title, message, data))


async def keep(tenant_id, user_id, channel, title, error):
    """Runs after the answer, so it has its own transaction. The manager reads it in `deliveries`."""
    async with database.AsyncSessionLocal() as db:
        await database.bind_tenant(db, tenant_id)
        await db.execute(text("""DELETE FROM deliveries WHERE tenant_id = :t
            AND created_at < clock_timestamp() - make_interval(days => :days)"""), dict(t=tenant_id, days=KEPT_DAYS))
        db.add(Delivery(tenant_id=tenant_id, user_id=user_id, channel=channel, title=title, error=error))
        await db.commit()


async def notify(db, tenant_id, event, recipients, title, message, kind=NotificationType.SYSTEM, reference=None,
                 student=None):
    """Persist one in-app notification per recipient in the operation's transaction."""
    tenant = await db.get(Tenant, tenant_id)
    if not tenant or not tenant.preferences.get("events", {}).get(event, True):
        return
    for recipient in set(recipients):
        await create_notification(db, tenant_id, recipient, title, message, kind, reference, event, student)


async def create_notification(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    title: str,
    message: str,
    notification_type: NotificationType,
    reference_id: Optional[uuid.UUID] = None,
    reference_type: Optional[str] = None,
    student_id: Optional[uuid.UUID] = None,
) -> Notification | None:
    """Veritabanında yeni bir bildirim satırı oluşturur (Transaction commit edilmez)."""
    
    if notification_type in (NotificationType.SESSION_APPROVED, NotificationType.SESSION_BOOKED,
                              NotificationType.SESSION_CANCELLED) and reference_type != "session":
        tenant = await db.get(Tenant, tenant_id)
        if not tenant or not tenant.preferences.get("events", {}).get("session", True):
            return None
    notification = Notification(
        tenant_id=tenant_id,
        user_id=user_id,
        title=title,
        message=message,
        type=notification_type,
        reference_id=reference_id,
        reference_type=reference_type,
        student_id=student_id,
    )
    
    db.add(notification)
    return notification


async def dispatch_notification(
    db: AsyncSession,
    background_tasks: BackgroundTasks,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    title: str,
    message: str,
    notification_type: NotificationType,
    reference_id: Optional[uuid.UUID] = None,
    reference_type: Optional[str] = None,
    send_email: bool = False,
    user_email: Optional[str] = None,
    student_id: Optional[uuid.UUID] = None,
) -> Notification | None:
    """
    Bildirimi kaydeder, e-posta gönderir ve multi-tenant güvenlik ilkeleriyle FCM push tetikler.
    """
    
    # 1. Bildirimi Veritabanına Yaz
    result = await db.execute(select(Tenant).where(Tenant.id == tenant_id))
    tenant = result.scalar_one_or_none()
    if (notification_type == NotificationType.HOMEWORK_MISSING and tenant
            and not tenant.preferences.get("events", {}).get("missing", True)):
        return None
    notification = await create_notification(
        db=db,
        tenant_id=tenant_id,
        user_id=user_id,
        title=title,
        message=message,
        notification_type=notification_type,
        reference_id=reference_id,
        reference_type=reference_type,
        student_id=student_id,
    )

    # 2. E-posta Gönderimi İsteniyorsa
    if notification is None:
        return None
    if send_email and user_email:
        config = smtp_config(tenant)
        if config:
            background_tasks.add_task(deliver_mail, tenant_id, user_id, user_email, title, message, config)
        else:
            logger.info("SMTP yapılandırılmadı. E-posta gönderilmedi.")

    # 3. Push Bildirim Gönderim Mantığı (Tenant ve User Bazlı Güvenli Sorgu)
    if not push_open(tenant):
        return notification
    token_result = await db.execute(
        select(DeviceToken.fcm_token).where(
            DeviceToken.tenant_id == tenant_id,
            DeviceToken.user_id == user_id
        )
    )
    fcm_tokens = token_result.scalars().all()

    if fcm_tokens:
        payload_data = {
            "reference_id": str(reference_id) if reference_id else "",
            "reference_type": str(reference_type) if reference_type else "",
            "route": "/homework-detail" if reference_type == "HOMEWORK" else "/"
        }
        background_tasks.add_task(deliver_push, tenant_id, user_id, fcm_tokens, title, message, payload_data)

    return notification


async def mark_all_as_read(db: AsyncSession, tenant_id: uuid.UUID, user_id: uuid.UUID) -> int:
    """Kullanıcının okunmamış tüm bildirimlerini tek seferde okundu işaretler."""
    
    stmt = (
        update(Notification)
        .where(
            Notification.tenant_id == tenant_id,
            Notification.user_id == user_id,
            Notification.is_deleted.is_(False),
            Notification.is_read.is_(False)
        )
        .values(is_read=True)
    )
    
    result = await db.execute(stmt)
    await db.commit()
    return result.rowcount
