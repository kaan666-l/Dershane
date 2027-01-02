"""An answer may only leave after its changes are stored."""
import httpx
import pytest

from backend.app import database
from backend.app.main import app


def test_every_address_commits_before_it_answers():
    found = []

    def walk(dependant):
        if dependant.call is database.get_db_session:
            found.append(dependant.scope)
        for child in dependant.dependencies:
            walk(child)

    def routes(router):
        for route in router.routes:
            if hasattr(route, "dependant"):
                walk(route.dependant)
            for nested in (getattr(route, "original_router", None), getattr(route, "app", None)):
                if hasattr(nested, "routes"):
                    routes(nested)

    routes(app)
    assert len(found) > 120 and set(found) == {"function"}


@pytest.mark.asyncio
@pytest.mark.parametrize("fails", [False, True])
async def test_failed_commit_is_never_answered_with_success(monkeypatch, fails):
    steps = []

    class Session:
        info = {}

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            steps.append("closed")

        async def execute(self, *_):
            return self

        def mappings(self):
            return self

        def all(self):
            return []

        async def commit(self):
            steps.append("commit")
            if fails:
                raise ConnectionError

        async def rollback(self):
            steps.append("rollback")

    async def observed(scope, receive, send):
        async def note(message):
            if message["type"] == "http.response.start":
                steps.append(message["status"])
            await send(message)
        await app(scope, receive, note)

    monkeypatch.setattr(database, "AsyncSessionLocal", Session)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=observed), base_url="http://localhost") as api:
        answer = await api.get("/auth/institutions", params={"q": "a"})
    assert steps == (["commit", "rollback", "closed", 500] if fails else ["commit", "closed", 200])
    assert answer.json() == ({"detail": "Beklenmeyen bir sorun oluştu. Lütfen daha sonra tekrar deneyin."} if fails else [])
