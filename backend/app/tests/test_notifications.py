"""
Bildirim ve Multi-Tenant SMTP Testleri (`tests/test_notifications.py`)
===================================================================
"""

import pytest
import uuid
from unittest.mock import AsyncMock, MagicMock
from fastapi import BackgroundTasks

from backend.app.services import push_service
from backend.app.models.notification import NotificationType
from backend.app.services.notification_service import (
    create_notification,
    dispatch_notification,
    _send_real_email, send_push_notification,
)


@pytest.mark.asyncio
async def test_create_notification_model():
    """Bildirim objesinin veritabanı modeline uygun olarak doğru oluşturulduğunu test eder."""
    db_session_mock = MagicMock()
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
@pytest.mark.parametrize("mail,has_device", [(True, False), (True, True), (False, True), (False, False)])
async def test_dispatch_notification_adds_background_task(monkeypatch, mail, has_device):
    # Do not use the developer's SMTP credentials, even if dotenv loaded them.
    for key in ("MAIL_USERNAME", "MAIL_PASSWORD", "MAIL_FROM", "MAIL_SERVER", "MAIL_PORT"):
        monkeypatch.delenv(key, raising=False)
    if mail:
        monkeypatch.setenv("MAIL_USERNAME", "sender@example.invalid")
        monkeypatch.setenv("MAIL_PASSWORD", uuid.uuid4().hex)

    tenant_result = MagicMock()
    tenant_result.scalar_one_or_none.return_value = None
    devices = MagicMock()
    tokens = [uuid.uuid4().hex] if has_device else []
    devices.scalars.return_value.all.return_value = tokens
    db = MagicMock()
    db.execute = AsyncMock(side_effect=[tenant_result, devices])
    tasks = BackgroundTasks()
    notification = await dispatch_notification(
        db=db, background_tasks=tasks, tenant_id=uuid.uuid4(), user_id=uuid.uuid4(),
        title="Test", message="Test", notification_type=NotificationType.HOMEWORK_MISSING,
        send_email=True, user_email="student@example.invalid",
    )
    db.add.assert_called_once_with(notification)
    assert db.execute.await_count == 2
    functions = [task.func for task in tasks.tasks]
    assert functions.count(_send_real_email) == int(mail)
    assert functions.count(send_push_notification) == int(has_device)
    assert len(functions) == int(mail) + int(has_device)


@pytest.mark.asyncio
@pytest.mark.parametrize("invalid", [False, True])
async def test_firebase_unavailable_is_private(monkeypatch, tmp_path, caplog, capsys, invalid):
    path = tmp_path / "missing.json"
    if invalid:
        path.write_text("invalid", encoding="utf8")
    monkeypatch.setenv("FIREBASE_CREDENTIALS_PATH", str(path))
    fake = MagicMock()
    fake.get_app.side_effect = ValueError()
    monkeypatch.setattr(push_service, "firebase_admin", fake)
    monkeypatch.setattr(push_service, "credentials", MagicMock(), raising=False)
    push_service.credentials.Certificate.side_effect = ValueError("private-detail")
    delivery = MagicMock()
    monkeypatch.setattr(push_service, "messaging", delivery, raising=False)
    caplog.set_level("INFO")
    await send_push_notification(["device-detail"], "private-title", "private-detail")
    delivery.send_each_for_multicast.assert_not_called()
    assert push_service.credentials.Certificate.call_count == int(invalid)
    output = caplog.text + capsys.readouterr().out
    for value in ("device-detail", "private-title", "private-detail", str(path)):
        assert value not in output


@pytest.mark.asyncio
async def test_firebase_delivery(monkeypatch):
    monkeypatch.setattr(push_service, "firebase_admin", MagicMock())
    delivery = MagicMock()
    monkeypatch.setattr(push_service, "messaging", delivery, raising=False)
    await send_push_notification(["device"], "Test", "Test", {"id": 3})
    assert delivery.MulticastMessage.call_args.kwargs["data"] == {"id": "3"}
    delivery.send_each_for_multicast.assert_called_once()



@pytest.mark.asyncio
async def test_invalid_smtp_port_does_not_block_notification(monkeypatch):
    monkeypatch.setenv("MAIL_USERNAME", "sender@example.invalid")
    monkeypatch.setenv("MAIL_PASSWORD", uuid.uuid4().hex)
    monkeypatch.setenv("MAIL_PORT", "invalid")
    result = MagicMock()
    result.scalar_one_or_none.return_value = None
    result.scalars.return_value.all.return_value = []
    db = MagicMock()
    db.execute = AsyncMock(return_value=result)
    tasks = BackgroundTasks()
    row = await dispatch_notification(
        db, tasks, uuid.uuid4(), uuid.uuid4(), "Test", "Test", NotificationType.HOMEWORK_MISSING,
        send_email=True, user_email="student@example.invalid",
    )
    db.add.assert_called_once_with(row)
    assert not tasks.tasks
