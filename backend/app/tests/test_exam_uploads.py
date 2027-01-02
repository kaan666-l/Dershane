"""One file is taken back or corrected as a whole. Other exams stay, warnings follow the results that are left."""
import json

import pytest

from backend.app.main import app
from backend.app.schemas.exam_layout import Plan
from backend.app.services.bulk_exams import net_check
from backend.app.services.exam_layouts import rewritten
from backend.app.tests.test_bulk_personal_exams import BULK, COLUMNS
from backend.app.tests.test_calendar_portal import portal, reassign
from backend.app.tests.test_exam_files import EXAMS, csv_file

UPLOADS = EXAMS + "/uploads"
RISKS = "/api/v1/guidance/risks"


@pytest.fixture
def desk(portal):
    api, login, ids, _ = portal

    async def upload(day, rights, title=None, **more):
        """Save one file for students 2 and 6. rights are their right answers out of ten."""
        app.state.limiter.reset()
        data = csv_file(COLUMNS, *[[f"Account {index} Test", "Fizik", "Optik", 10, right, 0, ""] for index, right in rights.items()])
        file = {"file": (f"deneme-{day}.csv", data)}
        digest = (await api.post(BULK + "/preview", files=file)).json()["digest"]
        payload = dict(title=title or f"TYT {day}", exam_date=f"2024-01-0{day}", digest=digest,
                       choices=[dict(key=key, student_id=ids[index]) for key, index in enumerate(rights)]) | more
        return await api.post(BULK, data={"payload": json.dumps(payload)}, files=file)

    async def nets(index):
        return [(exam["title"], exam["net"]) for exam in (await api.get(f"{EXAMS}/{ids[index]}")).json()]

    async def warnings(**query):
        return sorted((risk["reason"].partition(" · ")[0], risk["student_id"]) for risk in (await api.get(RISKS, params=query)).json())

    return api, login, ids, upload, nets, warnings


@pytest.mark.asyncio
async def test_a_wrong_file_goes_at_once_and_other_exams_stay(desk):
    api, login, ids, upload, nets, warnings = desk
    await reassign(api, ids[4], "OGRENCI_KOCU")
    await login(0)
    for day, rights in ((1, {2: 8, 6: 8}), (2, {2: 8, 6: 8}), (3, {2: 2, 6: 8})):
        assert (await upload(day, rights)).status_code == 201
    await login(1)
    assert await warnings() == [("TYT 3", ids[2])]
    await login(4)
    assert [row["title"] for row in (await api.get("/notifications/")).json()] == ["Başarı düşüşü uyarısı"]
    await login(0)
    last, _, first = (await api.get(UPLOADS)).json()
    assert (last["title"], last["file_name"], last["students"], last["withdrawn_at"], last["actor"]) == ("TYT 3", "deneme-3.csv", 2, None, "Account 0 Test")
    address = f"{UPLOADS}/{last['id']}/take-back"
    assert (await api.post(address, json=dict(reason=" "))).status_code == 422
    for index, code in ((2, 403), (3, 403), (4, 403), (5, 404)):  # Student, parent, another member of staff, another institution.
        await login(index)
        assert (await api.post(address, json=dict(reason="Yanlış dosya"))).status_code == code
        if code == 404 or index == 4:
            assert (await api.get(UPLOADS)).json() == []
    await login(1)
    taken = await api.post(address, json=dict(reason="Yanlış dosya"))
    assert taken.status_code == 200 and (taken.json()["reason"], taken.json()["withdrawn_by"]) == ("Yanlış dosya", "Account 1 Test")
    assert (await api.post(address, json=dict(reason="Yanlış dosya"))).status_code == 409
    # Diğer denemeler durur, yanlış sonuçtan doğan uyarı ve okunmamış bildirimi kalkar.
    assert await nets(2) == await nets(6) == [("TYT 2", 8), ("TYT 1", 8)] and await warnings() == []
    await login(4)
    assert (await api.get("/notifications/")).json() == []
    await login(0)
    assert [(row["title"], bool(row["withdrawn_at"])) for row in (await api.get(UPLOADS)).json()] == [("TYT 3", True), ("TYT 2", False), ("TYT 1", False)]
    assert (await upload(3, {2: 7, 6: 7})).status_code == 201 and (await nets(2))[0] == ("TYT 3", 7)


@pytest.mark.asyncio
async def test_warnings_are_worked_out_again_from_what_is_left(desk):
    api, login, ids, upload, nets, warnings = desk
    # 4. deneme, 2. ve 3. denemeye göre düşük. 2. deneme yanlışsa yerine 1. geçer ve düşüş kalmaz.
    for day, right in ((1, 2), (2, 9), (3, 5), (4, 4)):
        assert (await upload(day, {2: right})).status_code == 201
    await login(1)
    row, = (await api.get(RISKS)).json()
    assert "%42.9" in row["reason"] and row["risk_level"] == "CRITICAL"
    uploads = {item["title"]: item["id"] for item in (await api.get(UPLOADS)).json()}
    assert (await api.post(f"{UPLOADS}/{uploads['TYT 2']}/take-back", json=dict(reason="Yanlış sınıf"))).status_code == 200
    assert await warnings() == [] and [net for _, net in await nets(2)] == [4, 5, 2]
    # Çözülmüş uyarının notu, denemesi geri alınsa da durur. Değişen uyarının metni yeni netlerle yazılır.
    assert (await upload(2, {2: 6}, "TYT 2b")).status_code == 201
    (found,) = (await api.get(RISKS)).json()
    assert "%27.3" in found["reason"]
    assert (await api.patch(f"{RISKS}/{found['id']}/resolve", json=dict(note="Veliyle görüşüldü"))).status_code == 200
    assert (await api.post(f"{UPLOADS}/{uploads['TYT 4']}/take-back", json=dict(reason="Yanlış sınıf"))).status_code == 200
    kept, = (await api.get(RISKS, params=dict(resolved=True))).json()
    assert kept["resolution"] == "Veliyle görüşüldü" and await warnings() == []


@pytest.mark.asyncio
async def test_a_corrected_file_replaces_the_old_one_in_one_step(desk):
    api, login, ids, upload, nets, warnings = desk
    assert (await upload(1, {2: 3, 6: 4})).status_code == 201 and (await upload(2, {2: 5})).status_code == 201
    second, first = (await api.get(UPLOADS)).json()
    # Aynı denemenin ikinci kaydı düzeltme olmadan kabul edilmez. Başarısız düzeltme eski sonuçları silmez.
    assert (await upload(1, {2: 9})).status_code == 409
    assert (await upload(2, {2: 9}, corrects=first["id"])).status_code == 409
    assert (await nets(6)) == [("TYT 1", 4)] and (await nets(2)) == [("TYT 2", 5), ("TYT 1", 3)]
    fixed = await upload(1, {2: 9}, corrects=first["id"])
    assert fixed.status_code == 201
    assert (await nets(2)) == [("TYT 2", 5), ("TYT 1", 9)] and (await nets(6)) == []
    newest, _, old = (await api.get(UPLOADS)).json()
    assert newest["corrects"] == old["id"] == first["id"] and old["reason"] == "Yerine düzeltilmiş dosya yüklendi."
    assert (await upload(1, {2: 1}, corrects=first["id"])).status_code == 409
    assert (await upload(1, {2: 1}, "Başka", corrects="00000000-0000-4000-8000-000000000000")).status_code == 404
    await reassign(api, ids[4], "OGRENCI_KOCU")
    await login(4)
    assert (await upload(1, {2: 1}, "Başka", corrects=newest["id"])).status_code == 403
    await login(0)
    assert (await nets(2)) == [("TYT 2", 5), ("TYT 1", 9)]


@pytest.mark.asyncio
async def test_one_students_result_is_taken_back_too(desk):
    api, login, ids, _, nets, _ = desk
    topics = [dict(topic="Fizik", correct=5, wrong=0, blank=5)]
    assert (await api.post(EXAMS, json=dict(student_id=ids[2], title="Tek", exam_date="2024-01-01", topics=topics))).status_code == 201
    row, = (await api.get(UPLOADS)).json()
    assert (row["file_name"], row["student"], row["students"]) == (None, "Account 2 Test", 1)
    assert (await api.post(f"{UPLOADS}/{row['id']}/take-back", json=dict(reason="Başka öğrencinin sonucu"))).json()["student"] is None
    assert await nets(2) == []


def test_nets_of_the_file_are_compared():
    rows = [["Ad", "TYT D", "TYT Y", "TYT B", "TYT N"], ["A. Veli", "30", "4", "6", "29"], ["Ece", "20", "3", "17", "19,25"], ["Can", "1", "0", "0", "-"]]
    plan = Plan(line=0, student=0, lessons=[dict(name="TYT", correct=1, wrong=2, blank=3, net=4)])
    *_, nets = rewritten(rows, plan)
    assert net_check(nets, 4) == dict(checked=2, divisor=None, differences=[])
    wrong = net_check(nets, 3)
    assert wrong["divisor"] == 4 and wrong["differences"][0] == "2. satır · A. Veli · TYT: dosyada 29, hesaplanan 28,67"
    nets[0] = (*nets[0][:3], 12.5)
    assert net_check(nets, 4) == dict(checked=2, divisor=None, differences=["2. satır · A. Veli · TYT: dosyada 12,5, hesaplanan 29"])
