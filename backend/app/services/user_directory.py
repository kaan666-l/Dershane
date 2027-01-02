"""User directory: the list and the single-user reads share one response shape."""
from fastapi import HTTPException
from sqlalchemy import and_, select

from ..models import StudentProfile, TeacherProfile, User, UserRole
from . import second_step


def user_entry(user, branch=None, class_branch=None, classroom_id=None):
    """Accept a User or a directory row. Both expose the same public columns."""
    grade = (class_branch or "").split("-")[0].strip()
    return dict(
        id=user.id, tenant_id=user.tenant_id, first_name=user.first_name, last_name=user.last_name,
        email=user.email, phone=user.phone, role=user.role, is_active=user.is_active, branch=branch,
        grade_level=int(grade) if grade.isdecimal() else None, class_branch=class_branch, classroom_id=classroom_id,
    )


def profile_of(model, role):
    """Match only the live profile of the user's current role. Profiles left from an earlier role stay hidden."""
    return and_(model.user_id == User.id, model.tenant_id == User.tenant_id,
                model.is_deleted.is_(False), User.role == role)


async def enrich_user_response(user, db):
    """Kullanıcı objesine rolüne göre profil bilgilerini (branch, grade_level vb.) ekler."""
    if user.role == UserRole.OGRETMEN:
        columns, model = (TeacherProfile.branch,), TeacherProfile
    elif user.role == UserRole.OGRENCI:
        columns, model = (StudentProfile.class_branch, StudentProfile.classroom_id), StudentProfile
    else:
        return user_entry(user)
    profile = (await db.execute(select(*columns).where(
        model.user_id == user.id, model.tenant_id == user.tenant_id, model.is_deleted.is_(False),
    ))).one_or_none()
    return user_entry(user, **profile._mapping) if profile else user_entry(user)


async def list_directory(db, actor, role=None):
    """Read users and their profiles in one query, whatever the size of the institution."""
    query = select(
        User.id, User.tenant_id, User.first_name, User.last_name, User.email, User.phone, User.role, User.is_active,
        TeacherProfile.branch, StudentProfile.class_branch, StudentProfile.classroom_id,
        second_step.enabled().label("second_step"),
    ).select_from(User).outerjoin(TeacherProfile, profile_of(TeacherProfile, UserRole.OGRETMEN)).outerjoin(
        StudentProfile, profile_of(StudentProfile, UserRole.OGRENCI),
    ).where(User.tenant_id == actor.tenant_id, User.is_deleted.is_(False))
    if actor.role == UserRole.REHBERLIKCI:
        if role not in (None, UserRole.OGRENCI):
            raise HTTPException(403, "Yalnız öğrenci listesine erişebilirsiniz.")
        role = UserRole.OGRENCI
        query = query.where(User.is_active.is_(True))
    if role:
        query = query.where(User.role == role)
    # Joins do not keep the table's order, so ask for the creation order explicitly.
    rows = await db.execute(query.order_by(User.created_at, User.id))
    return [dict(user_entry(row, row.branch, row.class_branch, row.classroom_id),
                 second_step=row.second_step if actor.role == UserRole.MUDUR else None) for row in rows]
