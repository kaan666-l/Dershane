"""Papers asked of every student: what is missing, who may open a scan, and what a new term asks for again."""
from uuid import uuid4

import pytest
import pytest_asyncio

from backend.app.tests.test_calendar_portal import pdf_file, pdf_store, portal
from backend.app.tests.test_lesson_attendance import read

pytestmark = pytest.mark.asyncio
PAPERS = "/papers/"
DIPLOMA, FORM = "0a1b2c3d", "1b2c3d4e"


def asked(term="2026-2027", *more):
    return dict(papers=dict(term=term, kinds=[dict(key=DIPLOMA, title="Öğrenim belgesi"), dict(key=FORM, title="Kayıt formu", yearly=True), *more]))


@pytest_asyncio.fixture
async def desk(portal, pdf_store):
    api, login, ids, conn = portal
    assert (await api.patch("/tenants/me/settings", json=asked())).status_code == 200
    tenant = (await api.get("/users/me")).json()["tenant_id"]

    async def missing():
        answer = await api.get(PAPERS + "missing")
        assert answer.status_code == 200
        return {row["student_id"]: row["titles"] for row in answer.json()}

    async def put(kind, state="received", code=200, student=ids[2]):
        answer = await api.put(f"{PAPERS}students/{student}/{kind}", json=dict(state=state))
        assert answer.status_code == code, answer.text
        return {row["kind"]: row for row in answer.json()} if code == 200 else answer.json()["detail"]
    return api, login, ids, conn, tenant, pdf_store, missing, put


async def test_a_paper_leaves_the_list_when_it_is_handed_in(desk):
    api, _, ids, conn, tenant, _, missing, put = desk
    both = ["Öğrenim belgesi", "Kayıt formu"]
    assert await missing() == {ids[index]: both for index in (2, 6, 7)}
    handed = (await put(DIPLOMA))[DIPLOMA]
    assert (handed["state"], handed["by"], handed["file"], handed["term"]) == ("received", "Account 1 Test", None, "")
    assert (await put(FORM, "exempt"))[FORM]["term"] == "2026-2027"
    assert await missing() == {ids[index]: both for index in (6, 7)}
    taken_back = await api.delete(PAPERS + handed["paper_id"])
    assert [row["state"] for row in taken_back.json()] == ["missing", "exempt"]
    assert (await missing())[ids[2]] == ["Öğrenim belgesi"]
    await put(DIPLOMA)

    # A new term asks again for the yearly paper only. The old answer stays readable.
    assert (await api.patch("/tenants/me/settings", json=asked("2027-2028"))).status_code == 200
    assert (await missing())[ids[2]] == ["Kayıt formu"]
    rows = (await api.get(f"{PAPERS}students/{ids[2]}")).json()
    assert [(row["term"], row["state"], row["asked"]) for row in rows] == [("", "received", True), ("2027-2028", "missing", True), ("2026-2027", "exempt", False)]
    # A new name keeps what was handed in. A kind that is not asked for any more keeps its old name.
    renamed = dict(papers=dict(term="", kinds=[dict(key=DIPLOMA, title="Diploma örneği")]))
    assert (await api.patch("/tenants/me/settings", json=renamed)).status_code == 200
    rows = (await api.get(f"{PAPERS}students/{ids[2]}")).json()
    assert [(row["title"], row["asked"]) for row in rows] == [("Diploma örneği", True), ("Kayıt formu", False)]
    assert ids[2] not in await missing()
    assert "artık istenmiyor" in await put(FORM, code=404)
    assert (await api.put(f"{PAPERS}students/{ids[2]}/not-a-key", json=dict(state="received"))).status_code == 422
    # Nobody waits for the papers of a student who left.
    assert (await api.delete(f"/users/{ids[6]}")).status_code == 204
    assert ids[6] not in await missing()
    assert len(await read(conn, tenant, "SELECT 1 FROM student_papers")) == 2


async def test_only_the_manager_opens_a_scan(desk):
    api, login, ids, conn, tenant, files, missing, put = desk
    url = f"{PAPERS}students/{ids[2]}/{DIPLOMA}"
    scans = lambda: {path.name for path in files.rglob("*") if path.is_file()}
    assert (await api.put(f"{PAPERS}students/{ids[2]}/ffffffff/file", files=pdf_file())).status_code == 404
    assert (await api.put(url + "/file", files={"file": ("a.pdf", b"not a pdf", "application/pdf")})).status_code == 415
    assert not scans() and ids[2] in await missing()
    first = (await api.put(url + "/file", files=pdf_file("Diploma.pdf"))).json()[0]
    assert first["state"] == "received" and first["file"]["name"] == "Diploma.pdf"
    old, = scans()
    again = (await api.put(url + "/file", files=pdf_file("Yeni.pdf", 2))).json()[0]
    assert again["paper_id"] == first["paper_id"] and again["file"]["name"] == "Yeni.pdf" and len(scans()) == 1 and old not in scans()
    assert "Önce dosyayı silin" in await put(DIPLOMA, "exempt", 409)
    file = PAPERS + again["paper_id"] + "/file"
    opened = await api.get(file)
    assert opened.status_code == 200 and opened.content.startswith(b"%PDF-") and opened.headers["cache-control"] == "private, no-store"
    assert await read(conn, tenant, "SELECT actor_id::text, subject_id::text FROM security_events WHERE kind = 'paper_opened'") == [(ids[1], ids[2])]

    for index, code in ((0, 403), (2, 403), (3, 403), (4, 403), (5, 404)):
        await login(index)
        for call in (api.get(file), api.delete(file), api.delete(PAPERS + again["paper_id"]), api.get(f"{PAPERS}students/{ids[2]}"),
                     api.put(url, json=dict(state="exempt")), api.put(url + "/file", files=pdf_file())):
            assert (await call).status_code == code, index
    assert (await api.get(PAPERS + "missing")).json() == []  # The other institution asks for nothing.
    await login(1)
    assert len(await read(conn, tenant, "SELECT 1 FROM security_events WHERE kind = 'paper_opened'")) == 1
    kept = (await api.delete(file)).json()[0]
    assert (kept["state"], kept["file"]) == ("received", None) and not scans()
    assert (await api.get(file)).status_code == 404 and (await api.delete(PAPERS + str(uuid4()))).status_code == 404
    await api.put(url + "/file", files=pdf_file())
    assert (await api.delete(PAPERS + again["paper_id"])).json()[0]["state"] == "missing" and not scans()


async def test_scans_go_away_with_the_person(desk):
    api, _, ids, conn, tenant, files, _, put = desk
    assert (await api.put(f"{PAPERS}students/{ids[2]}/{DIPLOMA}/file", files=pdf_file())).status_code == 200
    await put(DIPLOMA, student=ids[7])
    rules = dict(data=dict(rules=dict(papers=dict(basis="contract", years=0))))
    assert (await api.patch("/tenants/me/settings", json=rules)).status_code == 200
    assert (await api.delete(f"/users/{ids[2]}")).status_code == 204
    due, = (await api.get("/data-requests/expired")).json()
    assert due["person_id"] == ids[2] and [part["title"] for part in due["parts"]] == ["Öğrenci belgeleri"]
    assert (await api.delete(f"/data-requests/expired/{ids[2]}")).status_code == 204
    assert [row for row, in await read(conn, tenant, "SELECT student_id::text FROM student_papers")] == [ids[7]]
    assert not [path for path in files.rglob("*") if path.is_file()]


async def test_the_list_of_kinds_is_checked(desk):
    api, *_ = desk
    for papers in (dict(kinds=[dict(title="Kayıt formu", yearly=True)]), dict(kinds=[dict(title="Form"), dict(title="FORM")]),
                   dict(kinds=[dict(key=DIPLOMA, title="Bir"), dict(key=DIPLOMA, title="İki")]), dict(kinds=[dict(key="x", title="Form")]),
                   dict(kinds=[dict(title="ab")]), dict(kinds=[dict(title=f"Belge {n}") for n in range(31)])):
        assert (await api.patch("/tenants/me/settings", json=dict(papers=papers))).status_code == 422, papers
    saved = (await api.patch("/tenants/me/settings", json=dict(papers=dict(kinds=[dict(title="Yeni belge")])))).json()["papers"]["kinds"]
    assert len(saved[0]["key"]) == 8 and (await api.get("/tenants/me/settings")).json()["papers"]["kinds"] == saved
