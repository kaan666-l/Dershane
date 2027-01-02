"""The one rule for what a linked parent may see. An ended link closes everything at once, because every query uses it.

An authorised parent sees lessons, attendance, homework, exams and notes. A payer sees contracts and instalments.
"""
from sqlalchemy import and_, or_, select

from ..models import Notification, NotificationType, StudentParent


def rights(tenant_id, *, money=False):
    return (StudentParent.tenant_id == tenant_id, StudentParent.is_deleted.is_(False),
            (StudentParent.payer if money else StudentParent.guardian).is_(True))


def readable(user):
    """Notifications about a child disappear together with the right to see what they tell."""
    def link(money):
        return select(StudentParent.id).where(
            *rights(user.tenant_id, money=money), StudentParent.parent_id == user.id,
            StudentParent.student_id == Notification.student_id).correlate(Notification).exists()

    money = Notification.type == NotificationType.REMINDER
    return or_(Notification.student_id.is_(None), and_(money, link(True)), and_(~money, link(False)))
