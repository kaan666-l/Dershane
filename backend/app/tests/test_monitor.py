"""The monitoring script against real TLS connections on this machine. Nothing leaves it."""
import asyncio
import json
import runpy
import socket
import ssl
import sys
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import ip_address
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat
from fastapi import FastAPI, HTTPException

from backend.app.core import request_log
from backend.app.tests.test_mail_delivery import mail_server
from backend.app.tests.test_smtp_tls import HOST

monitor = SimpleNamespace(**runpy.run_path(str(Path(__file__).parents[3] / "deploy" / "monitor.py")))
NOW = datetime.now(timezone.utc)
SECRET = "gizli-kanal-adresi"


@contextmanager
def site(folder, monkeypatch, *, days=90, trusted=True):
    """A local HTTPS server. `answers` maps a path to (status, body), `received` holds what was posted."""
    key, name = ec.generate_private_key(ec.SECP256R1()), x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "localhost")])
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).serial_number(x509.random_serial_number())
            .public_key(key.public_key()).not_valid_before(NOW - timedelta(days=9)).not_valid_after(NOW + timedelta(days=days, hours=1))
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ip_address("127.0.0.1"))]), critical=False).sign(key, SHA256()))
    chain = folder / "chain"
    chain.write_bytes(key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()) + cert.public_bytes(Encoding.PEM))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(chain)
    chain.write_bytes(cert.public_bytes(Encoding.PEM) if trusted else b"")
    if trusted:
        monkeypatch.setenv("SSL_CERT_FILE", str(chain))
    answers = {"/health": (200, '{"status": "ok"}'), "/ready": (200, '{"status": "ok"}'), "/" + SECRET: (200, "ok")}
    received = []

    class Handler(BaseHTTPRequestHandler):
        def answer(self):
            posted = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            status, body = answers.get(self.path, (404, ""))
            if self.command == "POST" and status == 200:
                received.append(json.loads(posted))
            self.send_response(status)
            if status == 302:
                self.send_header("Location", "/health")
            self.end_headers()
            self.wfile.write(body.encode())

        do_GET = do_POST = answer

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.handle_error = lambda *_: None  # A client that refuses the certificate is part of the test.
        server.socket = context.wrap_socket(server.socket, server_side=True)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            yield SimpleNamespace(url=f"https://127.0.0.1:{server.server_port}", answers=answers, received=received)
        finally:
            server.shutdown()


def configure(tmp_path, here, **extra):
    path = tmp_path / "monitor.json"
    path.write_text(json.dumps(dict(name="Deneme", state=str(tmp_path / "state.json"), webhook=f"{here.url}/{SECRET}") | extra))
    path.chmod(0o600)
    return monitor.load(path)


def test_outage_is_confirmed_told_repeated_and_resolved(tmp_path, monkeypatch, capsys):
    with site(tmp_path, monkeypatch) as here:
        config = configure(tmp_path, here, site=here.url + "/")

        def after(minutes):
            here.received.clear()
            assert monitor.run(config, NOW + timedelta(minutes=minutes)) == []
            return [(item["check"], item["state"], item["text"].split(" ")[0]) for item in here.received]

        assert after(0) == []
        here.answers["/ready"] = (503, "")
        assert after(1) == []  # Not yet confirmed.
        assert after(2) == [("database", "problem", "SORUN")]
        assert "veritabanına ulaşamıyor" in here.received[0]["text"]
        assert after(3) == after(241) == []
        assert after(242) == [("database", "problem", "SÜRÜYOR")]
        here.answers["/health"] = (502, "")  # The database is unknown now and must not count as recovered.
        assert after(243) == [] and after(244) == [("site", "problem", "SORUN")]
        here.answers |= {"/health": (200, '{"status": "ok"}'), "/ready": (200, "{}")}
        assert after(245) == [("site", "resolved", "DÜZELDİ"), ("database", "resolved", "DÜZELDİ")]
        assert "244 dakika" in here.received[1]["text"]
        assert after(246) == []
        here.answers["/ready"] = (503, "")
        assert after(247) == []
        here.answers["/ready"] = (200, "")
        assert after(248) == [] and json.loads((tmp_path / "state.json").read_text()) == {}  # One lost answer wakes nobody.
    assert SECRET not in capsys.readouterr().out


def test_message_that_nobody_accepted_is_tried_again(tmp_path, monkeypatch):
    with site(tmp_path, monkeypatch) as here:
        config = configure(tmp_path, here, disks=[str(tmp_path / "bagli-degil")])
        for answer in ((500, ""), (302, "")):  # Following the redirect would end at an address that answers 200.
            here.answers["/" + SECRET] = answer
            assert monitor.run(config, NOW) == ["webhook (HTTPError)"] and here.received == []
        here.answers["/" + SECRET] = (200, "")
        assert monitor.run(config, NOW) == [] and len(here.received) == 1
        (tmp_path / "bagli-degil").mkdir()
        here.answers["/" + SECRET] = (500, "")
        assert monitor.run(config, NOW) == ["webhook (HTTPError)"]
        here.answers["/" + SECRET] = (200, "")
        assert monitor.run(config, NOW) == [] and here.received[1]["state"] == "resolved"


def test_site_answers_that_are_not_healthy(tmp_path, monkeypatch):
    with site(tmp_path, monkeypatch) as here:
        for answer, text in (((502, ""), "kod 502"), ((302, ""), "kod 302"), ((200, "<html>"), "beklenen"), ((200, "[]"), "beklenen")):
            here.answers["/health"] = answer
            result = monitor.check_site(here.url)
            assert text in result["site"] and "database" not in result
    assert monitor.check_site(here.url) == {"site": "Siteye ulaşılamıyor."}
    assert monitor.check_certificate(here.url, NOW) == {}


@pytest.mark.parametrize("days,trusted,text", [(90, True, None), (14, True, None), (13, True, "13 gün"), (-1, True, "geçersiz"),
                                               (90, False, "geçersiz")])
def test_certificate(tmp_path, monkeypatch, days, trusted, text):
    with site(tmp_path, monkeypatch, days=days, trusted=trusted) as here:
        problem = monitor.check_certificate(here.url, NOW)["certificate"]
        assert text in problem if text else problem is None


def test_backup(tmp_path):
    path = tmp_path / "status.json"

    def check(content):
        path.write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8")
        return monitor.check_backup(path, 12, NOW)

    def hours(count):
        return (NOW - timedelta(hours=count)).isoformat()

    assert "okunamıyor" in monitor.check_backup(path, 12, NOW)["backup"]
    for broken in ("", "[]", '{"last_success": 5}', '{"last_success": "dün"}'):
        assert "okunamıyor" in check(broken)["backup"]
    assert check({"last_success": hours(11), "error": None, "missing_files": 0}) == {"backup": None, "backup files": None}
    assert "13 saat" in check({"last_success": hours(13), "error": None})["backup"]
    assert check({"last_success": hours(2), "error": "Disk dolu."})["backup"] == "Yedek alınamadı: Disk dolu. Son başarılı yedek 2 saat önce."
    assert "Hiç başarılı yedek yok" in check({"error": "x"})["backup"]
    assert "3 dosya" in check({"last_success": hours(1), "missing_files": 3})["backup files"]


def test_disk(tmp_path, monkeypatch):
    def check(free):
        monkeypatch.setattr(monitor.shutil, "disk_usage", lambda _: SimpleNamespace(total=1000, free=free))
        return monitor.check_disk(tmp_path)[f"disk {tmp_path}"]

    assert check(100) is None and "%9 boş" in check(90)


@pytest.mark.asyncio
async def test_error_rate_reads_the_log_the_application_writes(tmp_path, monkeypatch):
    lines = []
    monkeypatch.setattr(request_log.logger, "log", lambda _, line: lines.append(line))
    app = FastAPI()

    @app.get("/work/{status}")
    @app.get("/ready")
    async def work(status: int = 503):
        if status == 500:
            raise RuntimeError
        raise HTTPException(status)

    app.add_middleware(request_log.RequestLogMiddleware)

    async def visit(path, count):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False), base_url="http://x") as api:
            for _ in range(count):
                await api.get(path)
        log = tmp_path / "log"
        log.write_text("INFO: Started\n" + "\n".join(lines) + "\n5\n", encoding="utf-8")
        return monitor.check_errors([sys.executable, "-c", f"print(open({str(log)!r}).read())"])["errors"]

    assert await visit("/ready", 20) is None
    assert await visit("/work/404", 20) is None
    assert await visit("/work/500", 4) is None
    assert await visit("/work/503", 1) == "Son 25 istekten 5 tanesi hata verdi."
    assert await visit("/work/404", 80) is None  # Five of 105 is below the share.
    for command in ([sys.executable, "-c", "raise SystemExit(1)"], [str(tmp_path / "yok")]):
        assert "okunamıyor" in monitor.check_errors(command)["errors"]


@pytest.mark.asyncio
@pytest.mark.parametrize("port", [465, 587])
async def test_mail_channel(tmp_path, monkeypatch, port):
    async with mail_server(tmp_path, monkeypatch, direct_tls=port == 465) as (messages, names, local):
        connect = socket.create_connection
        monkeypatch.setattr(socket, "create_connection", lambda address, *args, **kwargs: connect(
            ("127.0.0.1", local) if address == (HOST, port) else address, *args, **kwargs))
        mail = dict(server=HOST, port=port, username="izleme", password="x", to="sorumlu@example.org") | {"from": "izleme@example.org"}
        text = "SORUN · Deneme: Siteye ulaşılamıyor.\nBaşlangıç: şimdi"
        assert await asyncio.to_thread(monitor.tell, {"mail": mail}, "site", "problem", text) == (["mail"], [])
        assert names == [HOST] and messages[0]["To"] == "sorumlu@example.org"
        assert messages[0]["Subject"] == text.splitlines()[0] and messages[0].get_content().splitlines()[:2] == text.splitlines()
    accepted, refused = await asyncio.to_thread(monitor.tell, {"mail": mail}, "site", "problem", text)
    assert accepted == [] and len(refused) == 1


def test_heartbeat_stops_when_a_message_is_lost(tmp_path, monkeypatch):
    with site(tmp_path, monkeypatch) as here:
        config = configure(tmp_path, here, heartbeat=here.url + "/nabiz", disks=[str(tmp_path)])
        monkeypatch.setattr(monitor.shutil, "disk_usage", lambda _: SimpleNamespace(total=100, free=50))
        assert monitor.run(config, NOW) == ["heartbeat (HTTPError)"]
        here.answers["/nabiz"] = (200, "")
        assert monitor.run(config, NOW) == []


def test_wrong_settings_are_refused(tmp_path):
    good = dict(name="Deneme", state="state.json", webhook="https://example.org/" + SECRET)
    path = tmp_path / "monitor.json"
    with pytest.raises(monitor.Failed, match="okunamıyor"):
        monitor.load(path)
    for change, text in ((dict(webhok="x"), "webhok"), (dict(name=""), "name"), (dict(webhook="http://example.org/" + SECRET), "https"),
                         (dict(site="http://example.org"), "https"), (dict(mail={"server": "x"}), "password")):
        path.write_text(json.dumps(good | change))
        path.chmod(0o600)
        with pytest.raises(monitor.Failed, match=text) as caught:
            monitor.load(path)
        assert SECRET not in str(caught.value)
    path.write_text(json.dumps({key: value for key, value in good.items() if key != "webhook"}))
    path.chmod(0o600)
    with pytest.raises(monitor.Failed, match="kanalı"):
        monitor.load(path)
