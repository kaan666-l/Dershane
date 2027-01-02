"""Optional FCM delivery. Never log device identifiers or notification contents."""
import asyncio
import logging
import os
from pathlib import Path

try:
    import firebase_admin
    from firebase_admin import credentials, messaging
except ImportError:
    firebase_admin = None

logger = logging.getLogger(__name__)
PROJECT = Path(__file__).resolve().parents[3]


def _credentials_file() -> Path | None:
    """A relative name is looked up in the project and its backend folder, never in the working directory."""
    configured = (os.getenv("FIREBASE_CREDENTIALS_PATH") or "").strip()
    for folder in (PROJECT, PROJECT / "backend"):
        path = folder / (configured or "firebase_credentials.json")  # An absolute name replaces the folder.
        if path.is_file():
            return path
    if configured:
        logger.warning("Firebase hizmet hesabı dosyası bulunamadı. Push bildirimleri kapalı.")
    return None


def _initialize():
    if firebase_admin is None:
        return None
    try:
        return firebase_admin.get_app()
    except ValueError:
        pass

    path = _credentials_file()
    if path is None:
        return None
    try:
        return firebase_admin.initialize_app(credentials.Certificate(str(path)))
    except Exception:
        # The original error can carry the path or a part of the key.
        logger.warning("Firebase hizmet hesabı dosyası okunamadı veya geçersiz. Push bildirimleri kapalı.")
    return None


def ready() -> bool:
    return _initialize() is not None


async def send_push_notification(tokens: list[str], title: str, body: str, data: dict | None = None) -> str | None:
    """Returns the reason when no device took it."""
    if not tokens:
        return None
    app = _initialize()
    if app is None:
        logger.info("Firebase yapılandırılmadı. Push gönderilmedi.")
        return "Mobil bildirim hizmeti sunucuda hazır değil. Sistem yöneticinizle görüşün."

    taken = 0
    payload = {str(k): str(v) for k, v in (data or {}).items()}
    for start in range(0, len(tokens), 500):
        try:
            message = messaging.MulticastMessage(
                notification=messaging.Notification(title=title, body=body),
                data=payload or None, tokens=tokens[start:start + 500],
            )
            result = await asyncio.to_thread(messaging.send_each_for_multicast, message, app=app)
            taken += result.success_count
            logger.info("FCM başarılı: %d, başarısız: %d", result.success_count, result.failure_count)
        except Exception:
            logger.error("FCM gönderimi başarısız oldu.")
    return None if taken else "Kişinin kayıtlı cihazlarından hiçbirine ulaşılamadı."
