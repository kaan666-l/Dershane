"""Security headers on every kind of answer of the real application stack."""
import re
from base64 import b64encode
from hashlib import sha256
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio

from backend.app.core.request_log import RequestLogMiddleware
from backend.app.main import SECURITY_HEADERS, SecurityHeadersMiddleware, app

API_POLICY = "default-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
CRASH = "/security-headers-test/crash"


async def crash():
    raise RuntimeError("test")


@pytest_asyncio.fixture
async def api():
    routes = app.router.routes
    before = list(routes)
    app.state.limiter.reset()
    try:
        app.add_api_route(CRASH, crash)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as client:
            yield client
    finally:
        routes[:] = before
        app.state.limiter.reset()


def check(response, status, policy=API_POLICY):
    assert response.status_code == status
    for name, value in {
        "content-security-policy": policy,
        "referrer-policy": "same-origin",
        "x-content-type-options": "nosniff",
        "x-frame-options": "DENY",
    }.items():
        assert response.headers.get_list(name) == [value]


def directives(response):
    parts = (part.split() for part in response.headers["content-security-policy"].split(";"))
    return {name: sources for name, *sources in parts}


@pytest.mark.asyncio
async def test_api_and_error_answers(api):
    tenant = {"X-Tenant-ID": str(uuid4())}
    check(await api.get("/"), 200)
    check(await api.get("/openapi.json"), 200)
    check(await api.get("/users/me"), 403)
    check(await api.get("/users/me", headers={"X-Tenant-ID": "gecersiz"}), 403)
    check(await api.get("/users/me", headers=tenant), 401)
    check(await api.get("/olmayan-sayfa", headers=tenant), 404)
    check(await api.delete("/auth/login"), 405)
    check(await api.post("/auth/login", json={}), 422)
    check(await api.get(CRASH, headers=tenant), 500)


@pytest.mark.asyncio
async def test_options_answers(api):
    origin = {"Origin": "http://localhost:5173"}
    check(await api.options("/users/me", headers=origin | {"Access-Control-Request-Method": "GET"}), 200)
    check(await api.options("/users/me", headers=origin | {"Access-Control-Request-Method": "GIZLI"}), 400)
    check(await api.options("/users/me", headers={"Origin": "https://baska.example", "Access-Control-Request-Method": "GET"}), 400)
    check(await api.options("/users/me"), 405)


@pytest.mark.asyncio
async def test_error_outside_the_inner_layers():
    """The access record layer writes its own 500, so the headers must be added outside of it."""
    assert [layer.cls for layer in app.user_middleware[:2]] == [SecurityHeadersMiddleware, RequestLogMiddleware]

    async def broken(scope, receive, send):
        raise RuntimeError("test")

    stack = SecurityHeadersMiddleware(RequestLogMiddleware(broken), docs=set())
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=stack), base_url="http://localhost") as client:
        check(await client.get("/"), 500)


@pytest.mark.asyncio
@pytest.mark.parametrize("path, inline", [("/docs", 1), ("/docs/oauth2-redirect", 1), ("/redoc", 0)])
async def test_documentation_pages_allow_only_their_sources(api, path, inline):
    page = await api.get(path)
    check(page, 200, page.headers["content-security-policy"])
    assert int(page.headers["content-length"]) == len(page.content)
    policy = directives(page)
    scripts = re.findall(rb"<script>(.*?)</script>", page.content, re.S)
    assert len(scripts) == inline
    hashes = {f"'sha256-{b64encode(sha256(script).digest()).decode()}'" for script in scripts}
    assert {source for source in policy["script-src"] if source.startswith("'")} == hashes

    # Every address the installed FastAPI version writes into the page must be allowed.
    for source in re.findall(r'<script src="([^"]+)"', page.text):
        assert source in policy["script-src"]
    for tag in re.findall(r"<link [^>]+>", page.text):
        address = re.search('href="([^"]+)"', tag)[1]
        kind = "img-src" if "icon" in tag else "style-src"
        assert any(address == allowed or address.startswith(allowed + "/") for allowed in policy[kind])

    assert policy["default-src"] == policy["base-uri"] == policy["frame-ancestors"] == ["'none'"]
    every_source = [source for sources in policy.values() for source in sources]
    assert not {"*", "https:", "http:", "'unsafe-eval'"} & set(every_source)
    assert not any("*" in source for source in every_source)


@pytest.mark.asyncio
async def test_documentation_errors_keep_the_strict_policy(api):
    assert SECURITY_HEADERS["Content-Security-Policy"] == API_POLICY
    check(await api.post("/docs"), 405)
    check(await api.get("/docs/olmayan", headers={"X-Tenant-ID": str(uuid4())}), 404)
