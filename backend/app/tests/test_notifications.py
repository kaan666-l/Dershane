"""
Bildirim ve Multi-Tenant SMTP Testleri (`tests/test_notifications.py`)
===================================================================
"""

import pytest
import uuid
from unittest.mock import AsyncMock, MagicMock
from fastapi import BackgroundTasks

from backend.app.models.notification import NotificationType
from backend.app.services.notification_service import (
    create_notification,
    dispatch_notification,
    SmtpConfig
)


@pytest.mark.asyncio
async def test_create_notification_model():
    """Bildirim objesinin veritabanı modeline uygun olarak doğru oluşturulduğunu test eder."""
    db_session_mock = AsyncMock()
    tenant_id = uuid.uuid4()
    user_id = uuid.uuid4()

    notification = await create_notification(
        db=db_session_mock,
        tenant_id=tenant_id,
        user_id=user_id,
        title="Test Başlığı",
        message="Bu bir test mesajıdır.",
        notification_type=NotificationType.HOMEWORK_MISSING
    )

    # Veritabanı oturumuna eklendi mi kontrol et
    db_session_mock.add.assert_called_once()
    assert notification.title == "Test Başlığı"
    assert notification.message == "Bu bir test mesajıdır."
    assert notification.type == NotificationType.HOMEWORK_MISSING
    assert notification.tenant_id == tenant_id
    assert notification.user_id == user_id


@pytest.mark.asyncio
async def test_dispatch_notification_adds_background_task():
    """E-posta gönderimi istendiğinde background task mekanizmasının tetiklendiğini test eder."""
    db_session_mock = AsyncMock()
    background_tasks_mock = MagicMock(spec=BackgroundTasks)
    
    tenant_id = uuid.uuid4()
    user_id = uuid.uuid4()

    # Tenant sorgusu mock'lanıyor (SMTP ayarları için)
    execute_result_mock = MagicMock()
    execute_result_mock.scalar_one_or_none.return_value = None
    db_session_mock.execute.return_value = execute_result_mock

    await dispatch_notification(
        db=db_session_mock,
        background_tasks=background_tasks_mock,
        tenant_id=tenant_id,
        user_id=user_id,
        title="Ödev Eksik",
        message="Ödevinizi yapmadınız.",
        notification_type=NotificationType.HOMEWORK_MISSING,
        send_email=True,
        user_email="ogrenci@test.com"
    )

    # Bildirimin DB'ye eklendiğini doğrula
    db_session_mock.add.assert_called()
    
    # Arka plan görevine (background task) e-posta gönderim fonksiyonunun eklendiğini doğrula
    background_tasks_mock.add_task.assert_called_once()