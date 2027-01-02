"""Fills a made-up institution through the public address and later proves that nothing was lost. See rehearsal.sh.

    python rehearsal.py fill  https://localhost CA.crt STATE.json     only on an empty rehearsal installation
    python rehearsal.py check https://localhost CA.crt STATE.json

`fill` also moves one lesson into the past with psql (PGHOST, PGUSER, PGDATABASE), because attendance opens when the
lesson starts. STATE.json holds the passwords of the made-up accounts.
"""
import hashlib
import json
import secrets
import ssl
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

ISTANBUL = timezone(timedelta(hours=3))
NAMES = dict(OGRETMEN="Ayşe", OGRENCI="Çağrı", VELI="Gül")


def pdf():
    """One page with its own number, so two files are never equal."""
    parts = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
             b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 400 %d]>>" % (400 + secrets.randbelow(9999))]
    data, places = b"%PDF-1.5\n", []
    for number, part in enumerate(parts, start=1):
        places.append(len(data))
        data += b"%d 0 obj\n%s\nendobj\n" % (number, part)
    start = len(data)
    data += b"xref\n0 4\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % place for place in places)
    return data + b"trailer<</Size 4/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF\n" % start


class Site:
    def __init__(self, address, authority):
        self.http = httpx.Client(base_url=address + "/api/v1", verify=ssl.create_default_context(cafile=authority), timeout=30)
        self.tokens = {}

    def call(self, method, path, **values):
        answer = self.http.request(method, path, **values)
        if answer.status_code == 429:  # Ten sign-ins a minute. The rehearsal obeys the limit like everyone else.
            time.sleep(61)
            answer = self.http.request(method, path, **values)
        if answer.status_code not in (200, 201):
            raise SystemExit(f"HATA: {method} {path} {answer.status_code} {answer.text[:300]}")
        return answer

    def enter(self, state, role):
        self.http.headers.pop("Authorization", None)
        if role not in self.tokens:
            account = dict(email=state["mail"][role], password=state["password"])
            self.tokens[role] = self.call("POST", "/auth/login", json=account).json()["access_token"]
        self.http.headers["Authorization"] = "Bearer " + self.tokens[role]


def seen(site, state):
    """What each person sees. The phone number proves the encryption key, the files prove the upload volume."""
    site.enter(state, "MUDUR")
    attendance = site.call("GET", f"/study-sessions/{state['lesson']}/attendance").json()
    debts = site.call("GET", "/finance/contracts").json()
    site.enter(state, "OGRETMEN")
    sheet = site.call("GET", f"/homeworks/{state['homework']}/attachment").content
    site.enter(state, "OGRENCI")
    answer = site.call("GET", f"/homeworks/submissions/{state['submission']}/file").content
    site.enter(state, "VELI")
    children = site.call("GET", "/parent/my-children").json()
    return {
        "öğrenci ve veli bağı": [[child["id"], child["first_name"], child["last_name"], child["phone"]] for child in children],
        "yoklama": [[row["student_id"], row["status"]] for row in attendance],
        "taksit": sorted([row["due_date"], row["amount"], row["status"]] for debt in debts for row in debt["installments"]),
        "ödev dosyası": hashlib.sha256(sheet).hexdigest(),
        "teslim dosyası": hashlib.sha256(answer).hexdigest(),
    }


def fill(site, path):
    code = "prova" + secrets.token_hex(4)
    state = dict(password=secrets.token_urlsafe(12) + "aA1", mail={role: f"{role.lower()}@{code}.example.com" for role in ("MUDUR", *NAMES)})
    site.call("POST", "/auth/register", json=dict(tenant_name="Prova Kurumu", subdomain=code, first_name="Deniz", last_name="Prova",
                                                  email=state["mail"]["MUDUR"], password=state["password"]))
    site.enter(state, "MUDUR")
    people = {role: site.call("POST", "/users/", json=dict(
        email=state["mail"][role], password=state["password"], first_name=name, last_name="Prova", role=role, phone="+905550000000",
        **(dict(grade_level=8) if role == "OGRENCI" else {}))).json()["id"] for role, name in NAMES.items()}
    site.call("POST", "/users/link-parent", json=dict(
        student_id=people["OGRENCI"], parent_id=people["VELI"], confirmed=True))
    for days in range(3, 30):  # The first day that is no holiday.
        start = (datetime.now(ISTANBUL) + timedelta(days=days)).replace(hour=14, minute=0, second=0, microsecond=0)
        lesson = site.http.post("/study-sessions/assign", json=dict(
            teacher_id=people["OGRETMEN"], student_id=people["OGRENCI"], subject="Fen", start_datetime=start.isoformat(),
            end_datetime=(start + timedelta(minutes=45)).isoformat()))
        if lesson.status_code == 201:
            break
    else:
        raise SystemExit(f"HATA: Etüt atanamadı: {lesson.text[:300]}")
    state["lesson"] = lesson.json()["id"]
    subprocess.run(["psql", "-X", "-q", "-v", "ON_ERROR_STOP=1", "-v", f"id={state['lesson']}"], check=True, text=True, input=(
        "UPDATE study_sessions SET start_datetime = start_datetime - interval '35 days', end_datetime = end_datetime - interval '35 days' "
        "WHERE id = :'id';"))
    site.call("PUT", f"/study-sessions/{state['lesson']}/attendance", json=dict(student_id=people["OGRENCI"], status="absent"))
    site.call("POST", "/finance/contracts", json=dict(student_id=people["OGRENCI"], total_amount="999.99", installment_count=3,
                                                      first_due_date=str(start.date())))
    site.enter(state, "OGRETMEN")
    task = dict(title="Prova ödevi", description="Sayfa 4", due_date=(start + timedelta(days=90)).isoformat(), student_ids=[people["OGRENCI"]])
    state["homework"] = site.call("POST", "/homeworks/with-attachment", data=dict(payload=json.dumps(task)),
                                  files=dict(file=("ödev.pdf", pdf(), "application/pdf"))).json()["id"]
    state["submission"] = site.call("GET", f"/homeworks/{state['homework']}/submissions").json()[0]["submission_id"]
    site.enter(state, "OGRENCI")
    site.call("PUT", f"/homeworks/submissions/{state['submission']}/file", files=dict(file=("teslim.pdf", pdf(), "application/pdf")))
    state["seen"] = seen(site, state)
    path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    print("Prova kurumu yazıldı: öğrenci, yoklama, taksit, iki dosya ve veli bağı.")


def check(site, path):
    state = json.loads(path.read_text(encoding="utf-8"))
    now = seen(site, state)
    for name, value in state["seen"].items():
        print(("GEÇTİ   " if now[name] == value else "KALDI   ") + name)
    if now != state["seen"]:
        raise SystemExit("HATA: Prova verisi değişmiş.")


if __name__ == "__main__":
    command, address, authority, state_path = sys.argv[1:]
    {"fill": fill, "check": check}[command](Site(address, authority), Path(state_path))
