"""User directory cost and visibility rules on transaction-scoped PostgreSQL with real RLS."""
from uuid import uuid4

import pytest
from sqlalchemy import event, text

from backend.app.main import app
from backend.app.tests.test_calendar_portal import portal, reassign, scope

pytestmark = pytest.mark.asyncio
USERS = "/users/"
EMPTY = dict(branch=None, grade_level=None, class_branch=None, classroom_id=None, student_number=None, standing=None)


async def write(conn, tenant, sql, params):
    await scope(conn, tenant)
    await conn.execute(text(sql), params)
    await scope(conn, None)


async def add_people(conn, tenant, count):
    """Add the same number of students and teachers, each with a profile."""
    for role, table, column, value in (("OGRENCI", "student_profiles", "class_branch", "12-A"),
                                       ("OGRETMEN", "teacher_profiles", "branch", "Fizik")):
        keys = [uuid4() for _ in range(count)]
        await write(conn, tenant, """INSERT INTO users (id, tenant_id, first_name, last_name, email, password_hash, role, is_active)
            VALUES (:id, :t, 'Ek', 'Test', :email, 'disabled', :role, true)""",
                    [dict(id=key, t=tenant, email=f"{key}@example.com", role=role) for key in keys])
        await write(conn, tenant, f"INSERT INTO {table} (user_id, tenant_id, {column}) VALUES (:id, :t, :value)",
                    [dict(id=key, t=tenant, value=value) for key in keys])


async def measured(api, conn, url):
    """Return the response rows and every SELECT the request really sent."""
    statements = []

    def record(connection, cursor, statement, *_):
        if statement.lstrip().upper().startswith(("SELECT", "WITH")):
            statements.append(statement)

    event.listen(conn.sync_connection, "before_cursor_execute", record)
    try:
        response = await api.get(url)
    finally:
        event.remove(conn.sync_connection, "before_cursor_execute", record)
    assert response.status_code == 200
    return response.json(), statements


async def listed(api, url=USERS):
    response = await api.get(url)
    assert response.status_code == 200
    rows = {row["id"]: row for row in response.json()}
    assert len(rows) == len(response.json())
    return rows


def profile(row):
    return {key: row[key] for key in EMPTY}


async def test_query_count_does_not_grow_with_the_list(portal):
    api, _, _, conn = portal
    tenant = (await api.get("/users/me")).json()["tenant_id"]
    urls = {USERS: 40, USERS + "?role=OGRENCI": 20, USERS + "?role=OGRETMEN": 20}
    before = {url: await measured(api, conn, url) for url in urls}
    await add_people(conn, tenant, 20)
    for url, added in urls.items():
        rows, statements = await measured(api, conn, url)
        assert len(rows) == len(before[url][0]) + added
        assert len(statements) == len(before[url][1])
        directory, = [s for s in statements if "student_profiles" in s or "teacher_profiles" in s]
        assert not any(column in directory for column in ("password_hash", "tc_no", "fcm_token", "target_university"))
        assert sum(row["grade_level"] == 12 or row["branch"] == "Fizik" for row in rows) == added


async def test_profiles_follow_role_and_deletion(portal):
    api, login, ids, conn = portal
    tenant = (await api.get("/users/me")).json()["tenant_id"]
    room = (await api.post("/classrooms/", json=dict(name="Derslik A", capacity=20))).json()["id"]

    async def create(role, **fields):
        body = dict(email=f"{uuid4()}@example.com", password=uuid4().hex, first_name="Yeni", last_name="Kişi",
                    phone="05550000000", role=role, **fields)
        response = await api.post(USERS, json=body)
        assert response.status_code == 201
        expected = dict(EMPTY, id=response.json()["id"], tenant_id=tenant, classroom_name=None, email_verified=None, second_step=None, scope=None, erased=False,
                        is_active=True, **{key: body[key] for key in ("email", "first_name", "last_name", "phone", "role")})
        return response.json(), expected

    pupil, expected = await create("OGRENCI", class_branch="12-A", classroom_id=room)
    assert pupil == dict(expected, grade_level=12, class_branch="12-A", classroom_id=room)
    teacher, expected = await create("OGRETMEN", branch="Fizik")
    assert teacher == dict(expected, branch="Fizik")

    student = "INSERT INTO student_profiles (user_id, tenant_id, class_branch, classroom_id) VALUES (:u, :t, :c, :r)"
    await write(conn, tenant, student, dict(u=ids[2], t=tenant, c="11 - B", r=room))
    await write(conn, tenant, student, dict(u=ids[6], t=tenant, c="Mezun", r=None))
    # Öğretmenin eski öğrenci profili ve silinmiş öğretmen profili görünmez.
    await write(conn, tenant, student, dict(u=ids[0], t=tenant, c="10-C", r=room))
    await write(conn, tenant, "INSERT INTO teacher_profiles (user_id, tenant_id, branch, is_deleted) VALUES (:u, :t, 'Kimya', true)",
                dict(u=ids[4], t=tenant))
    rows = await listed(api)
    # Yalnız müdürün listesi bu bilgileri taşır. Yeni personelin sorumluluğu boştur.
    seen, duty = dict(second_step=False), dict(scope=dict(everyone=False, students=0))
    assert rows[pupil["id"]] == pupil | seen and rows[teacher["id"]] == teacher | seen | duty
    assert profile(rows[ids[2]]) == dict(branch=None, grade_level=11, class_branch="11 - B", classroom_id=room, student_number=None, standing=None)
    assert profile(rows[ids[6]]) == dict(EMPTY, class_branch="Mezun")
    for index in (0, 1, 3, 4, 7):
        assert profile(rows[ids[index]]) == EMPTY

    changed = await api.patch(f"/users/{teacher['id']}/role", json=dict(role="OGRENCI_KOCU"))
    assert changed.status_code == 200 and changed.json() == dict(teacher, role="OGRENCI_KOCU", branch=None)
    await write(conn, tenant, "UPDATE student_profiles SET is_deleted=true WHERE user_id=:u", dict(u=pupil["id"]))
    rows = await listed(api)
    assert rows[teacher["id"]] == changed.json() | seen | duty
    assert rows[pupil["id"]] == dict(pupil, **EMPTY) | seen

    # Kendi profili aynı alanları verir, ek olarak derslik adını taşır.
    app.state.limiter.reset()
    await login(2)
    me = (await api.get("/users/me")).json()
    assert me["classroom_name"] == "Derslik A" and me["email_verified"] is False
    same = rows[ids[2]].keys() - {"classroom_name", "email_verified", "second_step"}
    assert {key: me[key] for key in same} == {key: rows[ids[2]][key] for key in same}


async def test_visibility_by_role_status_and_tenant(portal):
    api, login, ids, conn = portal
    tenant = (await api.get("/users/me")).json()["tenant_id"]
    assert (await api.delete(USERS + ids[6])).status_code == 204
    await write(conn, tenant, "UPDATE users SET is_deleted=true WHERE id=:u", dict(u=ids[7]))
    rows = await listed(api)
    assert rows.keys() == {ids[index] for index in (0, 1, 2, 3, 4, 6)}
    assert [key for key, row in rows.items() if not row["is_active"]] == [ids[6]]
    assert (await listed(api, USERS + "?role=OGRENCI")).keys() == {ids[2], ids[6]}
    assert (await listed(api, USERS + "?role=VELI")).keys() == {ids[3]}

    async def switch(index):
        app.state.limiter.reset()
        await login(index)

    # Kurum dışındaki kişiler ve öğrenci olmayanlar öğretmenin listesinde yer almaz.
    pupils = {ids[2], ids[6]}
    await switch(0)
    assert await listed(api) == {key: rows[key] | dict(second_step=None) for key in pupils}
    for role in ("OGRENCI_KOCU", "REHBERLIKCI"):
        await switch(1)
        await reassign(api, ids[4], role)
        await switch(4)
        if role == "OGRENCI_KOCU":
            assert (await listed(api)).keys() == pupils
    # Rehberlikçi yalnız aktif öğrencileri görür.
    for url in (USERS, USERS + "?role=OGRENCI"):
        assert (await listed(api, url)).keys() == {ids[2]}
    for role in ("MUDUR", "OGRETMEN", "REHBERLIKCI", "VELI", "OGRENCI_KOCU"):
        refused = await api.get(USERS, params=dict(role=role))
        assert refused.status_code == 403 and refused.json()["detail"] == "Yalnız öğrenci listesine erişebilirsiniz."
    for index in (2, 3):
        await switch(index)
        assert (await api.get(USERS)).status_code == 403
    await switch(5)
    assert (await listed(api)).keys() == {ids[5]}
