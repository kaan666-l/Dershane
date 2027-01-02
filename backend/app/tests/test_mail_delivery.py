"""The two mail endpoints end to end, against a TLS mail server on this machine. Nothing leaves it."""
import asyncio
import re
import socket
from contextlib import asynccontextmanager
from email import message_from_bytes
from email.policy import default
from uuid import uuid4

import httpx
import pytest

from backend.app.tests.test_attendance_accounts import account_fixture, email_for
from backend.app.tests.test_smtp_tls import HOST, server_context

pytestmark = pytest.mark.asyncio


@asynccontextmanager
async def mail_server(folder, monkeypatch, *, direct_tls=False, unknown=()):
    """Yield the received messages, the requested certificate names and the local port. Unknown recipients are refused."""
    names, messages = [], []
    tls = server_context(folder, monkeypatch, names)

    async def accept(reader, writer):
        writer.write(b"220 local.test\r\n")
        secure = direct_tls
        while line := await reader.readline():
            verb = line.split()[0].decode().upper()
            if verb == "STARTTLS":
                writer.write(b"220 Ready\r\n")
                await writer.start_tls(tls)
                secure = True
            elif verb == "EHLO":
                writer.write(b"250-local.test\r\n250-STARTTLS\r\n250 AUTH PLAIN\r\n")
            elif verb == "AUTH":
                writer.write(b"235 OK\r\n" if secure else b"538 Encryption required\r\n")
            elif verb == "DATA":
                writer.write(b"354 Send data\r\n")
                messages.append(message_from_bytes(await reader.readuntil(b"\r\n.\r\n"), policy=default))
                writer.write(b"250 OK\r\n")
            elif verb == "RCPT" and any(address in line.decode() for address in unknown):
                writer.write(b"550 No such mailbox\r\n")
            elif verb == "QUIT":
                writer.write(b"221 Bye\r\n")
                break
            else:
                writer.write(b"250 OK\r\n")
        writer.close()

    async with await asyncio.start_server(accept, "127.0.0.1", 0, ssl=tls if direct_tls else None) as server:
        yield messages, names, server.sockets[0].getsockname()[1]


@pytest.mark.parametrize("port", [465, 587])
async def test_institution_account_sends_the_trial_message(tmp_path, monkeypatch, port):
    loop = asyncio.get_running_loop()
    connect, resolve = loop.sock_connect, loop.getaddrinfo
    async with (account_fixture(monkeypatch) as (app, _, ids, password, _, _),
                mail_server(tmp_path, monkeypatch, direct_tls=port == 465) as (messages, names, local)):
        async def public(host, *args, **kwargs):
            if host != HOST:
                return await resolve(host, *args, **kwargs)
            return [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("8.8.8.8", port))]

        async def redirect(sock, address):
            await connect(sock, ("127.0.0.1", local) if address == ("8.8.8.8", port) else address)

        monkeypatch.setattr(loop, "getaddrinfo", public)
        monkeypatch.setattr(loop, "sock_connect", redirect)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
            async def sign_in(index):
                result = await api.post("/auth/login", json=dict(email=email_for(ids[index]), password=password))
                api.headers["Authorization"] = "Bearer " + result.json()["access_token"]

            await sign_in(0)
            assert (await api.post("/tenants/me/test-email")).status_code == 403
            await sign_in(1)
            secret = uuid4().hex
            saved = await api.patch("/tenants/me/smtp-settings", json=dict(
                smtp_server=HOST, smtp_port=port, smtp_username="kurum@example.org", smtp_password=secret,
                smtp_from_email="bildirim@example.org", sender="Örnek Kurum"))
            assert saved.status_code == 200 and secret not in saved.text
            assert (await api.post("/tenants/me/test-email")).status_code == 200
    assert names == [HOST] and len(messages) == 1
    assert messages[0]["To"] == email_for(ids[1])
    assert messages[0]["From"] == "Örnek Kurum <bildirim@example.org>"
    assert "çalışıyor" in messages[0].get_content()


async def test_system_account_sends_a_code_that_changes_the_password(tmp_path, monkeypatch):
    loop = asyncio.get_running_loop()
    resolve = loop.getaddrinfo
    async with (account_fixture(monkeypatch) as (app, _, ids, password, _, tenant),
                mail_server(tmp_path, monkeypatch) as (messages, names, local)):
        async def here(host, *args, **kwargs):
            return await resolve("127.0.0.1" if host == HOST else host, *args, **kwargs)

        monkeypatch.setattr(loop, "getaddrinfo", here)
        for name, value in dict(MAIL_SERVER=HOST, MAIL_PORT=str(local), MAIL_USERNAME="sistem@example.org",
                                MAIL_PASSWORD=uuid4().hex, MAIL_FROM="sistem@example.org").items():
            monkeypatch.setenv(name, value)
        account, renewed = dict(email=email_for(ids[2]), subdomain=tenant.hex), uuid4().hex
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
            unknown = await api.post("/auth/forgot-password", json=dict(email=email_for(uuid4())))
            assert unknown.status_code == 202 and not messages
            known = await api.post("/auth/forgot-password", json=account)
            assert known.status_code == 202 and known.json() == unknown.json()
            assert names == [HOST] and len(messages) == 1 and messages[0]["To"] == account["email"]
            code = re.search(r"^\d{6}$", messages[0].get_content(), re.MULTILINE)[0]
            ticket = await api.post("/auth/password-reset/verify", json=dict(account, code=code))
            changed = await api.post("/auth/reset-password", json=dict(ticket.json(), password=renewed))
            assert changed.status_code == 204
            assert (await api.post("/auth/login", json=dict(account, password=password))).status_code == 401
            assert (await api.post("/auth/login", json=dict(account, password=renewed))).status_code == 200
