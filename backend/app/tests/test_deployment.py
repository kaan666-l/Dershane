"""The proxy in front of the application: which addresses it forwards and whose headers the application believes."""
import re
from http.cookies import SimpleCookie
from ipaddress import ip_address
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
import yaml
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from backend.app.core.request_log import VERSION
from backend.app.main import app
from backend.app.tests.test_attendance_accounts import account_fixture, email_for

ROOT = Path(__file__).resolve().parents[3]
SERVICES = yaml.safe_load((ROOT / "compose.yaml").read_text(encoding="utf-8"))["services"]
CADDY = SERVICES["api"]["environment"]["FORWARDED_ALLOW_IPS"]


def test_proxy_forwards_every_api_address_and_no_page():
    caddyfile = (ROOT / "deploy" / "Caddyfile").read_text(encoding="utf-8")
    forwarded = re.compile(re.search(r"@api path_regexp (\S+)", caddyfile)[1])
    addresses = {*app.openapi()["paths"], app.docs_url, app.redoc_url, app.openapi_url,
                 app.swagger_ui_oauth2_redirect_url}
    assert not [path for path in addresses if not forwarded.search(path)]
    for path in ("/login", "/assets/index.js", "/vite.svg", "/olmayan.js", "/usersx", "/api/v2/users"):
        assert not forwarded.search(path), path


def test_only_the_proxy_is_public_and_trusted():
    assert str(ip_address(CADDY)) == SERVICES["web"]["networks"]["app"]["ipv4_address"]  # One address, no range or *.
    assert [name for name, service in SERVICES.items() if "ports" in service] == ["web"]
    assert "MIGRATION_DATABASE_URL" not in SERVICES["api"]["environment"]
    assert SERVICES["api"]["environment"]["WEB_ORIGINS"] == ""  # Development addresses stay closed there.


@pytest.mark.asyncio
@pytest.mark.parametrize("version", ["", VERSION])
@pytest.mark.parametrize("peer, secure", [(CADDY, True), ("172.30.14.9", False)])
async def test_https_session_depends_on_the_trusted_proxy(monkeypatch, version, peer, secure):
    """On localhost the Secure flag follows the scheme alone, so it shows whether the header was believed."""
    async with account_fixture(monkeypatch) as (_, _, ids, password, _, _):
        transport = httpx.ASGITransport(app=ProxyHeadersMiddleware(app, trusted_hosts=CADDY), client=(peer, 40000))
        headers = {"X-Forwarded-Proto": "https", "X-Forwarded-For": "203.0.113.7"}
        async with httpx.AsyncClient(transport=transport, base_url="http://localhost", headers=headers) as api:
            def session(response):
                assert response.status_code == 200
                cookie = SimpleCookie(response.headers["set-cookie"])["dershane_refresh"]
                assert bool(cookie["secure"]) is secure and cookie["httponly"]
                assert cookie["samesite"].lower() == "strict" and cookie["path"] == version + "/auth/refresh"
                return {"Authorization": "Bearer " + response.json()["access_token"],
                        "Cookie": "dershane_refresh=" + cookie.value}

            account = dict(email=email_for(ids[2]), password=password)
            signed = session(await api.post(version + "/auth/login", json=account))
            api.cookies.clear()  # The cookie is sent by hand, because the test address itself is http.
            session(await api.post(version + "/auth/refresh", headers=signed))

            moved = await api.get(version + "/homeworks", headers={"X-Tenant-ID": str(uuid4())})
            assert moved.status_code == 307
            assert moved.headers["location"].startswith("https://" if secure else "http://")
