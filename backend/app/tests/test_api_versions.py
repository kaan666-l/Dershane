"""Old clients use root addresses, current ones use /api/v1. Both must reach the same operation with the same rules."""
import json
import logging
import re

import httpx
import pytest

from backend.app.core.api_usage import measure, report
from backend.app.core.request_log import VERSION, logger
from backend.app.main import app
from backend.app.tests.test_attendance_accounts import account_fixture, email_for
from backend.app.tests.test_calendar_portal import interval, portal
from backend.app.tests.test_manager_calendar import add_room, assign

# Service checks have one address without a version.
CHECKS = {"/", "/health", "/ready"}

# What installed clients may call. Removing a line needs a decision of its own, based on core/api_usage.py.
OLD = {
    "/auth":
        "post /forgot-password, get /institutions, post /login, post /logout, post /password-reset/verify, "
        "post /refresh, post /register, post /request-verification, post /reset-password, post /verify-email",
    "/availability":
        "get|post /, get /check, get /openings, get /teachers, post /upload-document/{teacher_id}, "
        "delete /{record_id}",
    "/class-schedules": "get|post /, get /today, delete /{lesson_id}",
    "/classrooms": "get|post /",
    "/dashboard": "get /, get /live",
    "/holidays": "get|post /, post /teacher-leaves, delete /teacher-leaves/{leave_id}, delete /{holiday_id}",
    "/homeworks":
        "get|post /, get /student/{student_id}, patch /submissions/{submission_id}, "
        "get|put /submissions/{submission_id}/file, post /with-attachment, "
        "delete|get|put /{homework_id}/attachment, get /{homework_id}/submissions",
    "/my-exams": "get|post /, post /preview, get /template",
    "/notifications": "get /, post /device-token, patch /read-all, patch /{notification_id}/read",
    "/parent": "get /child-sessions/{student_id}, get /my-children",
    "/study-sessions":
        "post /assign, get /assignment-options, get|put /attendance, post /book, get /calendar, "
        "get /reports/attendance, get /requests, get /schedule, patch /{session_id}/approve, "
        "get|patch|put /{session_id}/attendance, delete /{session_id}/cancel, patch /{session_id}/move, "
        "get /{session_id}/move-check",
    "/teacher-notes":
        "post /, get /child/{student_id}, get /mine, get /pending-count, get /review, put /{note_id}, "
        "post /{note_id}/approve, get /{note_id}/openings, post /{note_id}/read, post /{note_id}/return, "
        "post /{note_id}/study-request, put /{note_id}/text, post /{note_id}/thank",
    "/tenants":
        "delete|put /me/logo, get /me/logo/{key}, get|patch /me/settings, get|patch /me/smtp-settings, "
        "post /me/test-email, get /me/usage, get|patch /me/visibility",
    "/users":
        "get|post /, get /audit, post /link-parent, get /me, patch /me/fcm-token, get|post /me/privacy, "
        "get /students/export, post /students/import, delete /{user_id}, patch /{user_id}/reactivate, "
        "patch /{user_id}/role",
}


def documented():
    return {(method, path): entry for path, methods in app.openapi()["paths"].items()
            for method, entry in methods.items()}


def content(entry):
    """The operation without the parts that FastAPI derives from its address."""
    text = json.dumps({key: value for key, value in entry.items() if key not in ("operationId", "deprecated")})
    return text.replace("_api_v1_", "_").replace(" Api V1 ", " ")


def test_every_old_address_has_a_current_copy():
    found = documented()
    assert {("get", path) for path in CHECKS} == {key for key in found if key[1] in CHECKS}
    root = {key for key in found if key[1] not in CHECKS and not key[1].startswith(VERSION + "/")}
    old = {(method, prefix + path) for prefix, entries in OLD.items() for entry in entries.split(", ")
           for methods, path in [entry.split(" ")] for method in methods.split("|")}
    assert len(old) == 104 and old <= root
    for method, path in root:
        before, now = found[method, path], found[method, VERSION + path]
        assert content(before) == content(now), path
        assert before["deprecated"] and "deprecated" not in now, path
    names = [entry["operationId"] for entry in found.values()]
    assert len(names) == len(set(names))


@pytest.mark.asyncio
async def test_roles_get_the_same_answer_at_both_addresses(portal):
    api, login, ids, _ = portal
    await add_room(api, "A")
    await assign(api, teacher_id=ids[0], student_id=ids[2], **interval("2024-06-03"))
    paths = sorted(path for method, path in documented()
                   if method == "get" and path not in CHECKS and "{" not in path and not path.startswith(VERSION + "/"))
    seen = set()

    async def compare(**options):
        for path in paths:
            before, now = await api.get(path, **options), await api.get(VERSION + path, **options)
            kind = "content-type"
            assert (before.status_code, before.headers[kind]) == (now.status_code, now.headers[kind]), path
            bodies = [response.json() for response in (before, now)]
            if path.startswith("/dashboard/") and before.status_code == 200:
                for body in bodies:
                    body.pop("updated_at", None)  # The time of the answer itself.
            assert bodies[0] == bodies[1], path
            seen.add((path, before.status_code))

    for index in (0, 1, 2, 3, 5):
        app.state.limiter.reset()
        await login(index)
        await compare()
    await compare(headers={"X-Tenant-ID": str(ids[0])})  # Signed in, but asking for another institution.
    for role in ("OGRENCI_KOCU", "REHBERLIKCI"):
        app.state.limiter.reset()
        await login(1)
        assert (await api.patch(f"{VERSION}/users/{ids[4]}/role", json={"role": role})).status_code == 200
        await login(4)
        await compare()
    api.headers.pop("Authorization")
    await compare()
    assert {("/dashboard/", 200), ("/dashboard/", 403), ("/users/me", 200), ("/study-sessions/requests", 200),
            ("/availability/openings", 422), ("/parent/my-children", 200)} <= seen


@pytest.mark.asyncio
@pytest.mark.parametrize("version, other", [("", VERSION), (VERSION, "")])
async def test_session_renews_at_the_address_it_started(monkeypatch, version, other):
    async with account_fixture(monkeypatch) as (_, _, ids, password, _, _):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as api:
            async def renew(base):
                response = await api.post(base + "/auth/refresh")
                if response.status_code == 200:
                    api.headers["Authorization"] = "Bearer " + response.json()["access_token"]
                return response

            signed = await api.post(version + "/auth/login", json=dict(email=email_for(ids[2]), password=password))
            api.headers["Authorization"] = "Bearer " + signed.json()["access_token"]
            for response in (signed, await renew(version)):
                assert response.status_code == 200
                assert re.search("; Path=([^;]+)", response.headers["set-cookie"])[1] == version + "/auth/refresh"
            assert (await renew(other)).status_code == 401  # The browser keeps the cookie to one address.
            assert (await renew(version)).status_code == 200
            assert (await api.get(other + "/users/me")).status_code == 200
            assert (await api.post(version + "/auth/logout")).status_code == 204
            assert "dershane_refresh" not in api.cookies
            assert (await api.get(other + "/users/me")).status_code == 401


@pytest.mark.asyncio
async def test_limits_count_both_addresses_together(portal):
    api, _, _, _ = portal
    app.state.limiter.reset()
    account = dict(email="yok@example.com", password="yanlis")
    codes = [(await api.post(version + "/auth/login", json=account)).status_code for version in ("", VERSION) * 6]
    assert codes == [401] * 10 + [429] * 2


@pytest.mark.asyncio
async def test_usage_report_and_history(portal):
    api, _, _, _ = portal
    lines = []
    handler = logging.Handler()
    handler.emit = lambda record: lines.append(record.getMessage())
    logger.addHandler(handler)
    try:
        for version in ("", VERSION):
            assert (await api.patch(version + "/notifications/read-all")).status_code == 200
        history = (await api.get(VERSION + "/users/audit")).json()
        assert [row["path"] for row in history[:2]] == ["/notifications/read-all"] * 2
        for _ in range(2):
            assert (await api.get("/homeworks/")).status_code == 200
        assert (await api.get(VERSION + "/guidance/risks")).status_code == 200
        for path in ("/", "/health"):  # test_health.py covers /ready.
            assert (await api.get(path)).status_code == 200
        assert (await api.get("/openapi.json")).status_code == 200
        assert (await api.get("/yok")).status_code == 404
        await api.options("/homeworks/", headers={"Origin": "https://okul.example", "Access-Control-Request-Method": "GET"})
        moved = await api.get(VERSION + "/homeworks")
        assert moved.status_code == 307 and moved.headers["location"].endswith(VERSION + "/homeworks/")
    finally:
        logger.removeHandler(handler)
    _, old = measure(["INFO started", "{", "[1]", *lines])
    assert old == {("GET", "/homeworks/"): 2, ("PATCH", "/notifications/read-all"): 1}
    assert list(report(lines)) == [
        "Yeni adres: 3", "Eski adres: 3", "Adresi bulunamayan veya kurumu bilinmeyen istek: 1",
        "      2  GET /homeworks/", "      1  PATCH /notifications/read-all"]
