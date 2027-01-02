"""The privacy notice is only read. Consent is asked, answered and taken back apart from it."""
from datetime import datetime, timedelta

import pytest
from sqlalchemy import text

from backend.app.core.audit import NOTICE
from backend.app.core.config import APP_TZ
from backend.app.core.data_inventory import INVENTORY, NOT_PERSONAL
from backend.app.main import app
from backend.app.schemas.institution import DataRules
from backend.app.tests.test_attendance_accounts import scope
from backend.app.tests.test_calendar_portal import portal

pytestmark = pytest.mark.asyncio
NOTICE_PATH, SETTINGS = "/users/me/privacy", "/tenants/me/settings"
PHOTO = dict(title="Fotoğraf paylaşımı", text="Etkinlik fotoğraflarımın kurumun sosyal medya hesabında paylaşılmasına izin veriyorum.")


async def test_every_table_is_in_the_inventory(portal):
    *_, conn = portal
    named = [table for kind in INVENTORY.values() for table in kind["tables"]]
    assert len(named) == len(set(named)) and not set(named) & set(NOT_PERSONAL)
    found = set(await conn.scalars(text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")))
    assert {*named, *NOT_PERSONAL} == found - {"alembic_version"}
    assert list(INVENTORY) == list(DataRules.model_fields)


async def test_the_institution_records_its_decisions(portal):
    api, login, _, _ = portal
    kinds = (await api.get("/tenants/me/data-inventory")).json()
    assert [kind["key"] for kind in kinds] == list(INVENTORY) and "tables" not in kinds[0]
    empty = (await api.get(SETTINGS)).json()["data"]
    assert empty["officer"] == "" and empty["verbis"] is None
    assert all(rule == dict(basis=None, years=None) for rule in empty["rules"].values())  # Nothing is decided for them.
    chosen = dict(empty, officer="Deniz Yılmaz", push="unused", verbis="exempt", assessed="2026-12-01", note="Hukukçu görüşü dosyada.")
    chosen["rules"] = dict(empty["rules"], money=dict(basis="law", years=10))
    assert (await api.patch(SETTINGS, json=dict(data=chosen))).json()["data"] == chosen
    assert (await api.get(SETTINGS)).json()["data"] == chosen
    for wrong in (dict(chosen, verbis="belki"), dict(chosen, rules=dict(money=dict(years=-1))), dict(chosen, rules=dict(other={}))):
        assert (await api.patch(SETTINGS, json=dict(data=wrong))).status_code == 422
    for index in (0, 2, 3):
        await login(index)
        assert (await api.get("/tenants/me/data-inventory")).status_code == 403
    await login(5)
    assert (await api.get(SETTINGS)).json()["data"]["officer"] == ""


async def test_the_notice_is_read_once_for_each_text(portal):
    api, login, ids, _ = portal

    async def unread():
        return (await api.get("/users/me")).json()["notice_unread"]

    await login(2)
    notice = (await api.get(NOTICE_PATH)).json()
    assert notice["notice"] == NOTICE and "onay" not in NOTICE.lower() and "rıza" not in NOTICE.lower()
    assert await unread()
    read = dict(version=notice["version"])
    first = (await api.post(NOTICE_PATH, json=read)).json()
    assert first["accepted"] and not await unread()
    assert (await api.post(NOTICE_PATH, json=read)).json() == first
    assert (await api.post(NOTICE_PATH, json=dict(read, accepted=False))).status_code == 422
    await login(1)
    policy = dict(label="v1.1", notice="Kurumun kendi metni", retention="", effective=datetime.now(APP_TZ).date().isoformat())
    assert (await api.patch(SETTINGS, json=dict(privacy=policy))).status_code == 200
    await login(2)
    assert await unread()
    assert (await api.post(NOTICE_PATH, json=read)).status_code == 409


async def test_an_old_first_text_is_not_mistaken_for_the_new_one(portal):
    """Institutions that saved their settings earlier keep the words that were in force then."""
    api, login, ids, conn = portal
    tenant = (await api.get("/users/me")).json()["tenant_id"]
    await login(2)
    version = (await api.get(NOTICE_PATH)).json()["version"]
    await scope(conn, tenant)
    await conn.execute(text("""UPDATE tenants SET preferences = preferences || jsonb_build_object('policies', jsonb_build_array(
        jsonb_build_object('label', 'v1.0', 'notice', 'Eski metin', 'effective', '2024-01-01', 'retention', ''))) WHERE id = :t"""),
                       dict(t=tenant))
    await scope(conn, None)
    old = (await api.get(NOTICE_PATH)).json()
    assert old["notice"] == "Eski metin" and old["version"] != version


async def test_consent_belongs_to_the_family_and_can_be_taken_back(portal):
    api, login, ids, conn = portal

    async def state(student=ids[2]):
        await login(1)
        item, = (await api.get("/consents/")).json()
        return next((row["state"], [(answer["parent"], answer["given"]) for answer in row["answers"]])
                    for row in item["students"] if row["student_id"] == str(student))

    async def say(index, given, student=ids[2], status=200):
        app.state.limiter.reset()
        await login(index)
        response = await api.put(f"/consents/{key}/answer", json=dict(student_id=str(student), given=given))
        assert response.status_code == status, response.text
        return response.json()

    for wrong in (dict(PHOTO, title=""), dict(PHOTO, text="Kısa"), dict(PHOTO, extra=1)):
        assert (await api.post("/consents/", json=wrong)).status_code == 422
    created, = (await api.post("/consents/", json=PHOTO)).json()
    key = created["key"]
    assert created["closed_at"] is None and {row["state"] for row in created["students"]} == {"waiting"}
    await login(3)
    item, = (await api.get("/consents/mine")).json()
    child, = item["students"]
    assert child["student_id"] == str(ids[2]) and child["given"] is None and item["text"] == PHOTO["text"]
    assert (await api.get("/parent/my-children")).status_code == 200  # Not answering closes nothing.

    await say(2, True)
    assert await state() == ("student_only", [(False, True)])
    await say(3, True)
    await say(3, True)  # A second press adds no second record.
    assert await state() == ("given", [(True, True), (False, True)])
    await say(2, False)
    assert await state() == ("refused", [(True, True), (False, False)])
    await say(2, True)
    await say(3, False)
    assert (await state())[0] == "refused"
    await say(3, True)
    history = (await api.get("/users/audit")).status_code
    assert history == 403
    await login(1)
    rows = [row for row in (await api.get("/users/audit")).json() if row["label"] == "Açık rıza"]
    assert [row["action"] for row in rows] == ["CONSENT", "REFUSE", "CONSENT", "REFUSE", "CONSENT", "CONSENT", "POST"]
    assert all(row["version"] == key for row in rows[:-1])

    await say(3, True, student=ids[6], status=404)   # Somebody else's child.
    await say(2, True, student=ids[6], status=404)
    for index in (0, 1):
        await say(index, True, status=403)           # Staff cannot answer for a family.
    await login(5)
    assert (await api.get("/consents/")).json() == []
    assert (await api.delete(f"/consents/{key}")).status_code == 404

    await login(1)
    link = f"/users/{ids[2]}/parents/{ids[3]}"
    assert (await api.patch(link, json=dict(relation="anne", guardian=False, payer=True))).status_code == 204
    assert await state() == ("student_only", [(False, True)])  # Only parents authorised today count.
    await say(3, False, status=404)
    await login(3)
    assert (await api.get("/consents/mine")).json() == []

    await login(1)
    assert (await api.delete(f"/consents/{key}")).status_code == 204
    assert (await api.delete(f"/consents/{key}")).status_code == 404
    closed, = (await api.get("/consents/")).json()
    assert closed["closed_at"] and closed["text"] == PHOTO["text"]
    await say(2, False, status=404)
    assert (await state())[1] == [(False, True)]  # The evidence stays.


async def test_few_texts_are_asked_at_once(portal):
    api, _, _, _ = portal
    for number in range(10):
        created = await api.post("/consents/", json=dict(PHOTO, title=f"Konu {number}"))
        assert created.status_code == 201
    assert (await api.post("/consents/", json=PHOTO)).status_code == 409
    newest = created.json()[0]
    assert newest["title"] == "Konu 9"
    assert (await api.delete(f"/consents/{newest['key']}")).status_code == 204
    assert (await api.post("/consents/", json=PHOTO)).status_code == 201
