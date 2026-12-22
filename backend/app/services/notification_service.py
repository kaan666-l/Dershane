"""
Bildirim Servisi (`app/services/notification_service.py`)
================================================================
Bildirim oluşturma ve Multi-Tenant (Kurum bazlı) e-posta & push gönderimi.
Clean Architecture prensiplerine uygun, ayrıştırılmış modüler yapı.
"""

import logging
import uuid
import os
from dataclasses import dataclass
from typing import Optional
from dotenv import load_dotenv

import aiosmtplib
from email.message import EmailMessage
from fastapi import BackgroundTasks
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.models.notification import Notification, NotificationType
from backend.app.models.user import Tenant

from backend.app.services.push_service import send_push_notification
from backend.app.models.device_token import DeviceToken

# .env dosyasındaki değişkenleri sisteme yükle
load_dotenv()

logger = logging.getLogger(__name__)


# --- 1. YARDIMCI VERİ SINIFLARI (DTOs) ---

@dataclass(repr=False)
class SmtpConfig:
    """SMTP yapılandırma ayarlarını taşıyan veri sınıfı (Data Transfer Object)."""
    host: str
    port: int
    username: str
    password: str
    from_email: str


# --- 2. YARDIMCI (PRIVATE) FONKSİYONLAR ---

async def _resolve_smtp_config(db: AsyncSession, tenant_id: uuid.UUID) -> Optional[SmtpConfig]:
    """Only use the system credentials with the system SMTP host."""
    result = await db.execute(select(Tenant).where(Tenant.id == tenant_id))
    tenant = result.scalar_one_or_none()
    custom = tenant and any((tenant.smtp_server, tenant.smtp_port, tenant.smtp_username,
                             tenant.smtp_password, tenant.smtp_from_email))
    if custom:
        if not (tenant.smtp_server and tenant.smtp_username and tenant.smtp_password):
            return None
        return SmtpConfig(tenant.smtp_server, tenant.smtp_port or 587, tenant.smtp_username,
                          tenant.smtp_password, tenant.smtp_from_email or tenant.smtp_username)

    return system_smtp_config()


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


async def _send_real_email(email: str, subject: str, message: str, config: SmtpConfig) -> None:
    """
    Hazırlanmış SMTP konfigürasyonu ile asenkron e-posta fırlatır.
    Sadece e-posta gönderme işinden sorumludur (Single Responsibility).
    """
    msg = EmailMessage()
    msg["From"] = config.from_email
    msg["To"] = email
    msg["Subject"] = subject
    msg.set_content(message)

    try:
        await aiosmtplib.send(
            msg,
            hostname=config.host,
            port=config.port,
            username=config.username,
            password=config.password,
            use_tls=config.port == 465,
            start_tls=config.port != 465,
        )
        logger.info("SMTP gönderimi tamamlandı.")
    except Exception:
        logger.error("SMTP gönderimi başarısız oldu.")


# --- 3. ANA İŞ MANTIĞI (CORE SERVICES) ---

async def create_notification(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    title: str,
    message: str,
    notification_type: NotificationType,
    reference_id: Optional[uuid.UUID] = None,
    reference_type: Optional[str] = None,
) -> Notification:
    """Veritabanında yeni bir bildirim satırı oluşturur (Transaction commit edilmez)."""
    
    notification = Notification(
        tenant_id=tenant_id,
        user_id=user_id,
        title=title,
        message=message,
        type=notification_type,
        reference_id=reference_id,
        reference_type=reference_type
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
) -> Notification:
    """
    Bildirimi kaydeder, e-posta gönderir ve multi-tenant güvenlik ilkeleriyle FCM push tetikler.
    """
    
    # 1. Bildirimi Veritabanına Yaz
    notification = await create_notification(
        db=db,
        tenant_id=tenant_id,
        user_id=user_id,
        title=title,
        message=message,
        notification_type=notification_type,
        reference_id=reference_id,
        reference_type=reference_type
    )

    # 2. E-posta Gönderimi İsteniyorsa
    if send_email and user_email:
        smtp_config = await _resolve_smtp_config(db, tenant_id)
        
        if smtp_config:
            background_tasks.add_task(_send_real_email, user_email, title, message, smtp_config)
        else:
            logger.info("SMTP yapılandırılmadı. E-posta gönderilmedi.")

    # 3. Push Bildirim Gönderim Mantığı (Tenant ve User Bazlı Güvenli Sorgu)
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
        background_tasks.add_task(send_push_notification, fcm_tokens, title, message, payload_data)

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