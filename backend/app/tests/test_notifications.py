"""
Bildirim ve Multi-Tenant SMTP Testleri (`tests/test_notifications.py`)
===================================================================
"""

import json

import firebase_admin
import pytest
import uuid
from unittest.mock import AsyncMock, MagicMock
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat
from fastapi import BackgroundTasks

from backend.app.models import Tenant
from backend.app.services import push_service
from backend.app.models.notification import NotificationType
from backend.app.services.notification_service import (
    create_notification,
    dispatch_notification,
    deliver_mail, deliver_push, send_push_notification,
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
@pytest.mark.parametrize("mail,has_device,channel", [
    (True, False, "contract"), (True, True, "contract"), (False, True, "contract"), (False, False, "contract"),
    (True, True, "unused"), (True, True, None)])
async def test_dispatch_notification_adds_background_task(monkeypatch, mail, has_device, channel):
    # Do not use the developer's SMTP credentials, even if dotenv loaded them.
    for key in ("MAIL_USERNAME", "MAIL_PASSWORD", "MAIL_FROM", "MAIL_SERVER", "MAIL_PORT"):
        monkeypatch.delenv(key, raising=False)
    if mail:
        monkeypatch.setenv("MAIL_USERNAME", "sender@example.invalid")
        monkeypatch.setenv("MAIL_PASSWORD", uuid.uuid4().hex)

    tenant_result = MagicMock()
    tenant_result.scalar_one_or_none.return_value = Tenant(name="Kurum", preferences={"data": {"push": channel}})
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
    opened = channel == "contract"
    assert db.execute.await_count == 1 + opened  # A closed channel does not even read the device addresses.
    functions = [task.func for task in tasks.tasks]
    assert functions.count(deliver_mail) == int(mail)
    assert functions.count(deliver_push) == int(has_device and opened)
    assert len(functions) == int(mail) + int(has_device and opened)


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


@pytest.fixture
def service_account(tmp_path, monkeypatch):
    """A project folder with a well-formed account of a project that does not exist. Nothing is sent with it."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()).decode()
    account = dict(type="service_account", project_id="olmayan-proje", private_key=pem,
                   client_email="test@olmayan-proje.invalid", token_uri="https://token.invalid/")
    (tmp_path / "backend").mkdir()
    (tmp_path / "elsewhere").mkdir()
    monkeypatch.setattr(push_service, "PROJECT", tmp_path)
    monkeypatch.chdir(tmp_path / "elsewhere")
    yield tmp_path, json.dumps(account)
    for app in list(firebase_admin._apps.values()):
        firebase_admin.delete_app(app)


@pytest.mark.parametrize("place, configured", [
    ("account.json", "account.json"), ("backend/account.json", "account.json"),
    ("backend/account.json", "backend/account.json"), ("backend/firebase_credentials.json", None),
    ("elsewhere/account.json", "{absolute}"),
])
def test_firebase_file_is_found_from_any_working_directory(service_account, monkeypatch, caplog, place, configured):
    project, account = service_account
    (project / place).write_text(account, encoding="utf-8")
    if configured:
        monkeypatch.setenv("FIREBASE_CREDENTIALS_PATH", configured.format(absolute=project / place))
    else:
        monkeypatch.delenv("FIREBASE_CREDENTIALS_PATH")
    assert push_service._initialize().project_id == "olmayan-proje"
    assert not caplog.records


@pytest.mark.parametrize("problem", ["missing", "working directory only", "unreadable"])
def test_firebase_file_problem_is_reported_without_its_path(service_account, monkeypatch, caplog, problem):
    project, account = service_account
    monkeypatch.setenv("FIREBASE_CREDENTIALS_PATH", "account.json")
    if problem == "working directory only":
        (project / "elsewhere" / "account.json").write_text(account, encoding="utf-8")
    if problem == "unreadable":
        (project / "account.json").write_text(account, encoding="utf-8")

        def denied(path):
            raise PermissionError(13, "Permission denied", path)

        monkeypatch.setattr(push_service.credentials, "Certificate", denied)
    assert push_service._initialize() is None
    assert [record.levelname for record in caplog.records] == ["WARNING"]
    assert "account" not in caplog.text and str(project) not in caplog.text


@pytest.mark.asyncio
async def test_firebase_delivery(monkeypatch):
    monkeypatch.setattr(push_service, "firebase_admin", MagicMock())
    delivery = MagicMock()
    monkeypatch.setattr(push_service, "messaging", delivery, raising=False)
    delivery.send_each_for_multicast.return_value = MagicMock(success_count=1, failure_count=0)
    assert await send_push_notification(["device"], "Test", "Test", {"id": 3}) is None
    assert delivery.MulticastMessage.call_args.kwargs["data"] == {"id": "3"}
    delivery.send_each_for_multicast.assert_called_once()
    delivery.send_each_for_multicast.return_value = MagicMock(success_count=0, failure_count=1)
    assert "hiçbirine ulaşılamadı" in await send_push_notification(["device"], "Test", "Test")
    delivery.send_each_for_multicast.side_effect = OSError
    assert "hiçbirine ulaşılamadı" in await send_push_notification(["device"], "Test", "Test")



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
