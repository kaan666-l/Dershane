"""Checking, changing and ending the link between a parent and a student. What a link opens is in parent_rights.py.

The emergency contact is a name and a phone number without an account, so it opens nothing.
"""
from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import and_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import aliased

from ..models import StudentParent, StudentProfile, User, UserRole
from ..models.candidate import Candidate
from . import staff_scope
from .planning import full_name
from .security_events import note


async def student_of(db, user, student_id):
    await staff_scope.require_students(db, user, [student_id])
    student = await db.scalar(select(User).where(
        User.id == student_id, User.tenant_id == user.tenant_id, User.role == UserRole.OGRENCI,
        User.is_deleted.is_(False)).with_for_update())
    if student is None:
        raise HTTPException(404, "Öğrenci bulunamadı.")
    return student


def apply(link, user, data):
    """The caller holds the row lock. Only the manager decides who sees money."""
    payer = link.payer if data.payer is None else data.payer
    if user.role != UserRole.MUDUR and payer != link.payer:
        raise HTTPException(403, "Taksit yetkisini yalnız müdür değiştirebilir.")
    link.relation, link.guardian, link.payer = data.relation, data.guardian, payer
    if data.confirmed:
        link.verified_at, link.verified_by = datetime.now(timezone.utc), user.id


def summary(link):
    return ",".join(name for name in ("guardian", "payer") if getattr(link, name))


async def link_of(db, user, student_id, parent_id):
    await student_of(db, user, student_id)
    link = await db.scalar(select(StudentParent).where(
        StudentParent.tenant_id == user.tenant_id, StudentParent.student_id == student_id,
        StudentParent.parent_id == parent_id, StudentParent.is_deleted.is_(False)).with_for_update())
    if link is None:
        raise HTTPException(404, "Bu veli öğrenciye bağlı değil.")
    return link


async def change(db, user, student_id, parent_id, data):
    link = await link_of(db, user, student_id, parent_id)
    apply(link, user, data)
    note(db, user, "parent_changed", parent_id, related=student_id, detail=summary(link))
    await db.commit()


async def end(db, user, student_id, parent_id):
    link = await link_of(db, user, student_id, parent_id)
    link.is_deleted, link.deleted_at = True, datetime.now(timezone.utc)
    note(db, user, "parent_unlinked", parent_id, related=student_id)
    await db.commit()


async def contacts(db, user, student_id):
    await student_of(db, user, student_id)
    checker = aliased(User)
    rows = (await db.execute(
        select(StudentParent, User, checker.first_name, checker.last_name)
        .join(User, and_(User.tenant_id == StudentParent.tenant_id, User.id == StudentParent.parent_id))
        .outerjoin(checker, and_(checker.tenant_id == StudentParent.tenant_id, checker.id == StudentParent.verified_by))
        .where(StudentParent.tenant_id == user.tenant_id, StudentParent.student_id == student_id,
               StudentParent.is_deleted.is_(False), User.is_deleted.is_(False))
        .order_by(User.first_name, User.id))).all()
    profile = await db.scalar(select(StudentProfile).where(
        StudentProfile.tenant_id == user.tenant_id, StudentProfile.user_id == student_id))
    asked = user.role == UserRole.MUDUR and await db.scalar(select(Candidate).where(
        Candidate.tenant_id == user.tenant_id, Candidate.student_id == student_id, Candidate.allowed_at.is_not(None)))
    return dict(
        outreach=dict(call=asked.allow_call, message=asked.allow_message, email=asked.allow_email, how=asked.allowed_how,
                      at=asked.allowed_at) if asked else None,
        student_number=profile.student_number if profile else None,
        parents=[dict(id=parent.id, name=full_name(parent.first_name, parent.last_name), email=parent.email, phone=parent.phone,
                      is_active=parent.is_active, relation=link.relation, guardian=link.guardian, payer=link.payer,
                      verified_at=link.verified_at, verified_by=full_name(*names) if link.verified_by else None)
                 for link, parent, *names in rows],
        emergency_name=profile.emergency_name if profile else None,
        emergency_phone=profile.emergency_phone if profile else None)


async def profile_of(db, user, student_id):
    await student_of(db, user, student_id)
    profile = await db.scalar(select(StudentProfile).where(
        StudentProfile.tenant_id == user.tenant_id, StudentProfile.user_id == student_id))
    if profile is None:
        profile = StudentProfile(tenant_id=user.tenant_id, user_id=student_id)
        db.add(profile)
    return profile


async def set_emergency(db, user, student_id, data):
    profile = await profile_of(db, user, student_id)
    profile.emergency_name, profile.emergency_phone = data.name, data.phone
    await db.commit()


async def set_number(db, user, student_id, number):
    profile = await profile_of(db, user, student_id)
    profile.student_number = number
    try:
        await db.commit()
    except IntegrityError as exc:
        raise HTTPException(409, "Bu numara başka bir öğrencide kayıtlı.") from exc
