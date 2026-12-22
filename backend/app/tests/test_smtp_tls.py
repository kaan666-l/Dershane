"""Exercise aiosmtplib and the TLS stack without sending mail off the test machine."""
import asyncio
import socket
import ssl
from datetime import datetime, timedelta, timezone
from secrets import token_urlsafe

import pytest
from cryptography import x509
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat

from backend.app.services.notification_service import SmtpConfig, _send_real_email, validate_server

HOST = "mail.example.org"
pytestmark = pytest.mark.asyncio


def server_context(folder, monkeypatch, names):
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, HOST)])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject)
            .serial_number(x509.random_serial_number()).public_key(key.public_key())
            .not_valid_before(now - timedelta(minutes=1)).not_valid_after(now + timedelta(hours=1))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(HOST)]), critical=False)
            .sign(key, SHA256()).public_bytes(Encoding.PEM))
    chain = folder / "local-chain"
    chain.write_bytes(key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()) + cert)
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    try:
        server.load_cert_chain(chain)
    finally:
        chain.unlink()
    server.sni_callback = lambda _, name, ctx: names.append(name)
    default_context = ssl.create_default_context

    def trust_fixture(purpose):
        return default_context(purpose, cadata=cert.decode("ascii"))

    monkeypatch.setattr(ssl, "create_default_context", trust_fixture)
    return server


@pytest.mark.parametrize("port,ip", [(465, "8.8.8.8"), (587, "2001:4860:4860::8888")])
@pytest.mark.parametrize("host", [HOST, "other.example.org"])
async def test_smtp_tls_transport(tmp_path, monkeypatch, port, ip, host):
    names, commands, targets, verified = [], [], [], []
    tls = server_context(tmp_path, monkeypatch, names)
    wrap = ssl.SSLContext.wrap_bio

    def observe(ctx, *args, **kwargs):
        if ctx.protocol == ssl.PROTOCOL_TLS_CLIENT:
            verified.append((kwargs.get("server_hostname"), ctx.verify_mode, ctx.check_hostname))
        return wrap(ctx, *args, **kwargs)

    monkeypatch.setattr(ssl.SSLContext, "wrap_bio", observe)

    async def accept(reader, writer):
        try:
            writer.write(b"220 local.test\r\n")
            while line := await reader.readline():
                verb = line.split()[0].decode()
                commands.append(verb)
                if verb == "STARTTLS":
                    writer.write(b"220 Ready\r\n")
                    await writer.start_tls(tls)
                elif verb == "EHLO":
                    writer.write(b"250-local.test\r\n250-STARTTLS\r\n250 AUTH PLAIN\r\n")
                elif verb == "AUTH":
                    writer.write(b"235 Authenticated\r\n")
                elif verb == "DATA":
                    writer.write(b"354 Send data\r\n")
                    await reader.readuntil(b"\r\n.\r\n")
                    writer.write(b"250 OK\r\n")
                elif verb == "QUIT":
                    writer.write(b"221 Bye\r\n")
                    break
                else:
                    writer.write(b"250 OK\r\n")
        except (ConnectionError, ssl.SSLError):
            if host == HOST:
                raise
        finally:
            writer.close()

    loop = asyncio.get_running_loop()
    connect = loop.sock_connect
    family = socket.AF_INET if port == 465 else socket.AF_INET6
    local = "127.0.0.1" if port == 465 else "::1"
    address = (ip, port) if port == 465 else (ip, port, 0, 0)
    async with await asyncio.start_server(accept, local, 0, ssl=tls if port == 465 else None) as server:
        async def resolve(domain, requested, **kwargs):
            assert (domain, requested) == (host, port)
            return [(family, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", address)]

        async def redirect(sock, target):
            targets.append(target)
            await connect(sock, server.sockets[0].getsockname())

        monkeypatch.setattr(loop, "getaddrinfo", resolve)
        monkeypatch.setattr(loop, "sock_connect", redirect)
        config = SmtpConfig(host, port, "sender@example.org", token_urlsafe(), "sender@example.org", custom=True)
        result = await _send_real_email("recipient@example.org", "Test", "Local", config)

    assert targets == [address] and names == [host]
    assert verified == [(host, ssl.CERT_REQUIRED, True)]
    assert ("STARTTLS" in commands) == (port == 587)
    if host == HOST:
        assert result is None and commands.count("EHLO") == (2 if port == 587 else 1)
        assert commands[-5:] == ["AUTH", "MAIL", "RCPT", "DATA", "QUIT"]
    else:
        assert "AUTH" not in commands and "MAIL" not in commands
        assert result and "sertifika" in result.lower()


async def test_reject_mixed_dns_answers(monkeypatch):
    from fastapi import HTTPException

    async def mixed(*args, **kwargs):
        return [(socket.AF_INET, 1, 6, "", ("8.8.8.8", 465)), (socket.AF_INET6, 1, 6, "", (blocked, 465, 0, 0))]

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", mixed)
    for blocked in ("::1", "fe80::1", "ff02::1", "fc00::1", "::ffff:127.0.0.1", "2001:db8::1"):
        with pytest.raises(HTTPException) as err:
            await validate_server(HOST, 465)
        assert err.value.status_code == 422
