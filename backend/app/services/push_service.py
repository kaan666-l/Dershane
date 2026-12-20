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


def _initialize():
    if firebase_admin is None:
        return None
    try:
        return firebase_admin.get_app()
    except ValueError:
        pass

    path = Path(os.getenv("FIREBASE_CREDENTIALS_PATH") or "firebase_credentials.json")
    try:
        if path.is_file():
            return firebase_admin.initialize_app(credentials.Certificate(str(path)))
    except Exception:
        logger.warning("Firebase yapılandırması geçersiz. Push bildirimleri kapalı.")
    return None


async def send_push_notification(tokens: list[str], title: str, body: str, data: dict | None = None) -> None:
    if not tokens:
        return
    app = _initialize()
    if app is None:
        logger.info("Firebase yapılandırılmadı. Push gönderilmedi.")
        return

    payload = {str(k): str(v) for k, v in (data or {}).items()}
    for start in range(0, len(tokens), 500):
        try:
            message = messaging.MulticastMessage(
                notification=messaging.Notification(title=title, body=body),
                data=payload or None, tokens=tokens[start:start + 500],
            )
            result = await asyncio.to_thread(messaging.send_each_for_multicast, message, app=app)
            logger.info("FCM başarılı: %d, başarısız: %d", result.success_count, result.failure_count)
        except Exception:
            logger.error("FCM gönderimi başarısız oldu.")
