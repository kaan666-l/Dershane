"""Papers the institution asks every student for, by kind and term. The list of kinds is an institution setting.

Only the manager opens them, and every opened scan leaves a security event. A scan is optional: the mark is enough.
"""
from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import and_, select

from ..models import StudentProfile, Tenant, User, UserRole
from ..models.student_paper import StudentPaper as Paper
from ..schemas.institution import Papers
from .enrolment import student_of
from .homework_files import commit_file, download, receive_pdf
from .planning import full_name
from .security_events import note


async def asked(db, tenant_id):
    """{(key, term): title} of what has to be handed in now."""
    rules = Papers(**(await db.get(Tenant, tenant_id)).preferences.get("papers", {}))
    return {(kind.key, rules.term if kind.yearly else ""): kind.title for kind in rules.kinds}


async def papers(db, actor, student_id):
    await student_of(db, actor, student_id)
    wanted, rows = await asked(db, actor.tenant_id), (await db.execute(select(Paper, User.first_name, User.last_name).join(User, and_(
        User.tenant_id == Paper.tenant_id, User.id == Paper.actor_id)).where(
        Paper.tenant_id == actor.tenant_id, Paper.student_id == student_id).order_by(Paper.decided_at.desc(), Paper.id))).all()
    found = {(paper.kind, paper.term): dict(
        paper_id=paper.id, kind=paper.kind, title=wanted.get((paper.kind, paper.term), paper.title), term=paper.term, state=paper.state,
        asked=(paper.kind, paper.term) in wanted, file=paper.attachment, by=full_name(first, last), at=paper.decided_at)
        for paper, first, last in rows}
    now = [found.pop((key, term), None) or dict(paper_id=None, kind=key, title=title, term=term, state="missing", asked=True, file=None, by=None, at=None)
           for (key, term), title in wanted.items()]
    return now + list(found.values())


async def missing(db, tenant_id):
    """Students with something still to hand in, and what it is."""
    wanted = await asked(db, tenant_id)
    if not wanted:
        return []
    handed = {tuple(row) for row in await db.execute(select(Paper.student_id, Paper.kind, Paper.term).where(
        Paper.tenant_id == tenant_id, Paper.kind.in_({key for key, _ in wanted})))}
    students = await db.execute(select(User.id, User.first_name, User.last_name, StudentProfile.class_branch).outerjoin(StudentProfile, and_(
        StudentProfile.tenant_id == User.tenant_id, StudentProfile.user_id == User.id, StudentProfile.is_deleted.is_(False))).where(
        User.tenant_id == tenant_id, User.role == UserRole.OGRENCI, User.is_active.is_(True), User.is_deleted.is_(False),
    ).order_by(User.first_name, User.last_name, User.id))
    return [dict(student_id=student, student=full_name(first, last), class_branch=branch, titles=titles)
            for student, first, last, branch in students
            if (titles := [title for (key, term), title in wanted.items() if (student, key, term) not in handed])]


async def expected(db, actor, student_id, kind, *, lock=False):
    """(title, term) of what this student has to hand in."""
    if (await student_of(db, actor, student_id, lock=lock)).erased_at:
        raise HTTPException(409, "Bu kişinin verileri silindi. Belge eklenemez.")
    for (key, term), title in (await asked(db, actor.tenant_id)).items():
        if key == kind:
            return title, term
    raise HTTPException(404, "Bu belge artık istenmiyor. Pencereyi kapatıp yeniden açın.")


async def slot(db, actor, student_id, kind):
    """The row of this kind in the present term, new when nothing was handed in. The locked student keeps it single."""
    title, term = await expected(db, actor, student_id, kind, lock=True)
    paper = await db.scalar(select(Paper).where(
        Paper.tenant_id == actor.tenant_id, Paper.student_id == student_id, Paper.kind == kind, Paper.term == term))
    if paper is None:
        paper = Paper(tenant_id=actor.tenant_id, student_id=student_id, kind=kind, title=title, term=term)
        db.add(paper)
    return paper


def decide(actor, paper, state):
    if paper.state != state:
        paper.state, paper.actor_id, paper.decided_at = state, actor.id, datetime.now(timezone.utc)


async def mark(db, actor, student_id, kind, state):
    paper = await slot(db, actor, student_id, kind)
    if paper.file_id and state != "received":
        raise HTTPException(409, "Bu belgenin dosyası yüklü. Önce dosyayı silin.")
    decide(actor, paper, state)
    await db.commit()


async def upload(db, actor, student_id, kind, file):
    await expected(db, actor, student_id, kind)  # A wrong address is answered before the file is read.
    pdf = await receive_pdf(db, actor, file)
    paper = await slot(db, actor, student_id, kind)
    decide(actor, paper, "received")
    await commit_file(db, paper, pdf)


async def paper_of(db, actor, paper_id, *, lock=False):
    query = select(Paper).where(Paper.id == paper_id, Paper.tenant_id == actor.tenant_id)
    paper = await db.scalar(query.with_for_update() if lock else query)
    if paper is None:
        raise HTTPException(404, "Belge bulunamadı. Pencereyi kapatıp yeniden açın.")
    return paper


async def read(db, actor, paper_id):
    paper = await paper_of(db, actor, paper_id)
    answer = await download(db, paper)
    note(db, actor, "paper_opened", paper.student_id)
    await db.commit()
    return answer


async def remove(db, actor, paper_id, *, only_file):
    """Take back the scan, or the whole mark. Without it the paper is missing again."""
    paper = await paper_of(db, actor, paper_id, lock=True)
    student_id = paper.student_id
    if not only_file:
        await db.delete(paper)
    await commit_file(db, paper, None)
    return student_id
