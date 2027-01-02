"""Result lists whose columns differ from the example file. Somebody explains the columns once, the institution keeps it.

A saved layout is found again by the titles of the columns, so a file with other columns is never read with it.
"""
import json
import re
from datetime import datetime, timezone
from hashlib import sha256

from fastapi import HTTPException
from sqlalchemy import and_, select
from sqlalchemy.exc import IntegrityError

from ..models import User, UserRole
from ..models.exam_layout import ExamLayout as Layout
from ..schemas.exam_layout import WIDEST, Plan
from .exam_files import ALIASES, TOTALS, fail, fold, lesson_key
from .names import full_name

MOST = 50
TOP = 30  # The titles are looked for in this many rows.
SHOWN = 12  # Rows that are shown while the columns are explained.
WHOLE = "Dersin tamamı"  # Topic of a result that is known for the whole lesson only.
HEADER = ("Öğrenci Adı Soyadı", "Öğrenci No", "Ders", "Konu Adı", "D", "Y")
PARTS = {**{key: ALIASES[key] for key in ("correct", "wrong", "blank")}, "net": {"n", "net"}}
# Titles that are common but may mean something else. They are only proposed, the person who uploads decides.
TITLES = {**ALIASES, "number": ALIASES["number"] | {"no", "ogr no", "okul no"}, "student": ALIASES["student"] | {"isim", "isim soyisim", "aday"}}
NOT_TAKEN = {"", "-", "–"}


def titles(rows, line, above):
    """Column titles of one row. With `above` the merged lesson name over them comes first."""
    if not above:
        return list(rows[line])
    upper, lower, name, result = rows[line - 1], rows[line], "", []
    for index in range(max(len(upper), len(lower))):
        own, over = lower[index] if index < len(lower) else "", upper[index] if index < len(upper) else ""
        name = over or name
        result.append(f"{name} {own}".strip() if own else over)
    return result


def digest(names, above):
    names = [fold(name) for name in names]
    while names and not names[-1]:
        names.pop()
    return sha256(json.dumps([above, names]).encode()).hexdigest()


def known(rows, layouts):
    """(layout, its plan for this file) when the titles of a saved layout are in the file."""
    for line in range(min(TOP, len(rows))):
        for above in (False, True):
            if (line or not above) and (layout := layouts.get(digest(titles(rows, line, above), above))):
                return layout, Plan(**{**layout.plan, "line": line})
    return None, None


def guess(rows, line, above):
    names = titles(rows, line, above)
    found, lessons = dict(line=line, above=above), {}
    for index, name in enumerate(names[:WIDEST]):
        plain = fold(name).rstrip(".:* ")
        if field := next((key for key, words in TITLES.items() if plain in words and key != "percent"), None):
            found.setdefault(field, index)
            continue
        words = name.split()
        part = next((key for key, short in PARTS.items() if len(words) > 1 and fold(words[-1]).strip("().:") in short), None)
        if part and lesson_key(" ".join(words[:-1])):
            title = re.sub(r"\s*\([^)]*\)", "", " ".join(words[:-1])).strip(" .:-")
            lessons.setdefault(fold(title), dict(name=title)).setdefault(part, index)
    if "topic" in found:
        return found
    return {key: found[key] for key in ("line", "above", "student", "number") if key in found} | dict(
        lessons=[lesson for lesson in lessons.values() if {"correct", "wrong"} <= lesson.keys()])


def best_guess(rows):
    """The row that explains most columns. Without any, the first row that looks like titles."""
    tries = [guess(rows, line, above) for line in range(min(TOP, len(rows))) for above in (False, True) if line or not above]
    best = max(tries, key=lambda found: len(found) + 3 * len(found.get("lessons", ())), default=None)
    if best and len(best) + len(best.get("lessons", ())) > 4:
        return best
    line = next((index for index, row in enumerate(rows[:TOP]) if sum(map(bool, row)) > 2), 0)
    return dict(line=line, above=False)


def rewritten(rows, plan):
    """The same results in the columns of the example file, the line each one came from, the rows without a result, and the nets written in the file."""
    def cell(row, place):
        return row[place] if place is not None and place < len(row) else ""

    first, extra = plan.line - plan.above, [name for name, place in (("SS", plan.total), ("B", plan.blank)) if place is not None]
    result = [*rows[:first], [*HEADER, *(["SS"] if plan.lessons else extra)]]
    lines, empty, nets = [*range(1, first + 1), plan.line + 1], [], []
    for line, row in enumerate(rows[plan.line + 1:], start=plan.line + 2):
        name = cell(row, plan.student)
        if not any(row) or fold(name) in TOTALS or any(word.startswith("ortalama") for word in fold(name).split()):
            continue
        person = [name, cell(row, plan.number)]
        if not plan.lessons:
            result.append([*person, *(cell(row, place) for place in (plan.lesson, plan.topic, plan.correct, plan.wrong)),
                           *(cell(row, place) for place in (plan.total, plan.blank) if place is not None)])
            lines.append(line)
            continue
        taken = 0
        for lesson in plan.lessons:
            counts = [cell(row, place) for place in (lesson.correct, lesson.wrong, lesson.blank)]
            # Three zeros mean the same as empty cells. With a question count, two zeros are a lesson left blank.
            if set(counts) <= NOT_TAKEN or lesson.blank is not None and set(counts) <= NOT_TAKEN | {"0"}:
                continue
            if lesson.questions:
                total = str(lesson.questions)
            else:
                total = str(sum(map(int, counts))) if all(re.fullmatch("[0-9]{1,3}", count) for count in counts) else ""
            result.append([*person, lesson.name, WHOLE, counts[0], counts[1], total])
            lines.append(line)
            taken += 1
            net = cell(row, lesson.net).replace(",", ".")
            if re.fullmatch(r"-?[0-9]{1,3}(\.[0-9]+)?", net) and all(re.fullmatch("[0-9]{1,3}", count) for count in counts[:2]):
                nets.append((f"{line}. satır · {name} · {lesson.name}", int(counts[0]), int(counts[1]), float(net)))
        if not taken:
            empty.append(f"{line}. satır · {name}" if name else f"{line}. satır")
    return result, lines, empty, nets


async def saved(db, tenant):
    return {layout.header: layout for layout in await db.scalars(select(Layout).where(Layout.tenant_id == tenant))}


def removable(actor, layout):
    return actor.role == UserRole.MUDUR or layout.actor_id == actor.id


async def everyone(db, actor):
    tenant = actor.tenant_id
    return [dict(id=layout.id, name=layout.name, lessons=len(layout.plan["lessons"]), actor=full_name(first, last), updated_at=layout.updated_at,
                 removable=removable(actor, layout))
            for layout, first, last in await db.execute(select(Layout, User.first_name, User.last_name).join(User, and_(
                User.tenant_id == Layout.tenant_id, User.id == Layout.actor_id)).where(Layout.tenant_id == tenant).order_by(Layout.name, Layout.id))]


async def explain(db, tenant, rows, line, above):
    """The first rows of a file with the meaning its columns seem to have."""
    if not rows:
        fail("Dosya boş.")
    layout = None
    if line is None:
        layout, plan = known(rows, await saved(db, tenant))
        found = plan.model_dump() if layout else best_guess(rows)
    elif line >= min(TOP, len(rows)) or above and not line:
        fail("Başlık satırını yeniden seçin.")
    else:
        found = guess(rows, line, above)
    start = max(0, found["line"] - 2)
    return dict(rows=[row[:WIDEST] for row in rows[:max(SHOWN, start + SHOWN)]], titles=titles(rows, found["line"], found["above"])[:WIDEST],
                guess=found, name=layout.name if layout else None)


async def keep(db, actor, rows, data):
    """Save how this file is read. The same titles replace what was saved for them before."""
    plan, names = data.plan, titles(rows, data.plan.line, data.plan.above)
    header, layouts = digest(names, plan.above), await saved(db, actor.tenant_id)
    layout = layouts.get(header)
    if layout is None:
        if len(layouts) >= MOST:
            raise HTTPException(409, f"En fazla {MOST} dosya düzeni saklanır. Önce kullanmadığınız birini silin.")
        layout = Layout(tenant_id=actor.tenant_id, header=header)
        db.add(layout)
    layout.name, layout.plan, layout.actor_id, layout.updated_at = data.name, plan.model_dump(), actor.id, datetime.now(timezone.utc)
    try:
        await db.flush()
    except IntegrityError as exc:
        raise HTTPException(409, "Bu dosya düzeni az önce başka biri tarafından kaydedildi. Belgeyi yeniden seçin.") from exc
    return dict(id=layout.id, name=layout.name, lessons=len(plan.lessons), actor=full_name(actor.first_name, actor.last_name),
                updated_at=layout.updated_at, removable=True)


async def forget(db, actor, key):
    layout = await db.scalar(select(Layout).where(Layout.tenant_id == actor.tenant_id, Layout.id == key).with_for_update())
    if layout is None:
        raise HTTPException(404, "Dosya düzeni bulunamadı. Listeyi yenileyin.")
    if not removable(actor, layout):
        raise HTTPException(403, "Bu düzeni yalnız kaydeden kişi veya müdür silebilir.")
    await db.delete(layout)
