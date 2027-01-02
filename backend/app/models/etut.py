"""
Akıllı Etüt & Birebir Randevu Modülü — Modeller (`app/models/etut.py`)
================================================================
Bu modül, öğretmen müsaitlik saatlerini ve öğrenci etüt randevularını yönetir.
Çift rezervasyonları (çakışmaları) engellemek için PostgreSQL seviyesinde 
ExcludeConstraint (dışlama kısıtlaması) ve btree_gist uzantısı kullanılmaktadır.
"""

from __future__ import annotations

import enum
import uuid
from datetime import date, datetime, time
from typing import Optional

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Index,
    SmallInteger,
    UniqueConstraint,
    String,
    Text,
    Time,
    and_,
    func,
    text,
)
from sqlalchemy import Enum as SAEnum
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.dialects.postgresql import ExcludeConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TenantIsolatedMixin, TimestampMixin


class ClassSchedule(TenantIsolatedMixin, Base):
    __tablename__ = "class_schedules"
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    classroom_id: Mapped[uuid.UUID]
    teacher_id: Mapped[uuid.UUID]
    subject: Mapped[str] = mapped_column(String(200))
    day_of_week: Mapped[int] = mapped_column(SmallInteger)
    start_time: Mapped[time] = mapped_column(Time)
    end_time: Mapped[time] = mapped_column(Time)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    starts_on: Mapped[date | None]  # Empty for a lesson that was added to the timetable directly.
    ends_on: Mapped[date | None]    # The first day without the lesson.

    __table_args__ = (
        CheckConstraint("day_of_week BETWEEN 0 AND 6 AND start_time < end_time"),
        CheckConstraint("starts_on < ends_on", name="ck_class_schedules_days"),
        ForeignKeyConstraint(["tenant_id", "classroom_id"], ["classrooms.tenant_id", "classrooms.id"]),
        ForeignKeyConstraint(["tenant_id", "teacher_id"], ["users.tenant_id", "users.id"]),
    )


class TeacherAvailability(TimestampMixin, TenantIsolatedMixin, Base):
    """Bir öğretmenin haftalık müsait olduğu gün ve saat aralıkları."""

    __tablename__ = "teacher_availabilities"

    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    teacher_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    
    # 0=Pazartesi ... 6=Pazar
    day_of_week: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    start_time: Mapped[time] = mapped_column(Time(timezone=False), nullable=False)
    end_time: Mapped[time] = mapped_column(Time(timezone=False), nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "teacher_id"],
            ["users.tenant_id", "users.id"],
            ondelete="CASCADE",
            name="fk_teacher_availabilities_teacher_same_tenant",
        ),
        CheckConstraint(
            "day_of_week >= 0 AND day_of_week <= 6",
            name="ck_teacher_availabilities_day_of_week_range",
        ),
        CheckConstraint(
            "end_time > start_time", name="ck_teacher_availabilities_end_after_start"
        ),
        Index(
            "ix_teacher_availabilities_tenant_teacher_day",
            "tenant_id",
            "teacher_id",
            "day_of_week",
        ),
    )


class StudySessionStatus(str, enum.Enum):
    PENDING = "PENDING"
    CONFIRMED = "CONFIRMED"  # Öğrenci koçu onayladı
    COMPLETED = "COMPLETED"  # Öğrenci katıldı
    ABSENT = "ABSENT"        # Öğrenci gelmedi / Devamsız
    CANCELLED = "CANCELLED"  # İptal edildi


class StudySession(TimestampMixin, TenantIsolatedMixin, Base):
    """Öğrenci-öğretmen birebir etüt/randevu kaydı."""

    __tablename__ = "study_sessions"

    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    teacher_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    student_id: Mapped[Optional[uuid.UUID]] = mapped_column(PGUUID(as_uuid=True))
    # Deferred FK proves a group has at least one member; all members are peers.
    group_member_id: Mapped[Optional[uuid.UUID]] = mapped_column(PGUUID(as_uuid=True))
    classroom_id: Mapped[Optional[uuid.UUID]] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    
    is_coaching: Mapped[bool] = mapped_column(Boolean, server_default="false", default=False)
    subject: Mapped[str] = mapped_column(String(200), nullable=False)
    start_datetime: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_datetime: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    
    status: Mapped[StudySessionStatus] = mapped_column(
        SAEnum(StudySessionStatus, name="study_session_status"),
        nullable=False,
        default=StudySessionStatus.PENDING,
        server_default=StudySessionStatus.PENDING.value,
    )
    attendance_status: Mapped[Optional[str]] = mapped_column(String(7), nullable=True)
    attendance_note: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True) 

    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "teacher_id"],
            ["users.tenant_id", "users.id"],
            ondelete="RESTRICT",
            name="fk_study_sessions_teacher_same_tenant",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "student_id"],
            ["users.tenant_id", "users.id"],
            ondelete="RESTRICT",
            name="fk_study_sessions_student_same_tenant",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "classroom_id"],
            ["classrooms.tenant_id", "classrooms.id"],
            ondelete="SET NULL",
            name="fk_study_sessions_classroom_same_tenant",
        ),
        UniqueConstraint("tenant_id", "id", name="uq_session_tenant_id"),
        CheckConstraint("num_nonnulls(student_id, group_member_id) = 1", name="ck_study_target"),
        ForeignKeyConstraint(
            ["tenant_id", "id", "group_member_id"],
            ["study_session_students.tenant_id", "study_session_students.session_id",
             "study_session_students.student_id"],
            name="fk_required_study_member", deferrable=True, initially="DEFERRED", use_alter=True,
        ),
        CheckConstraint(
            "end_datetime > start_datetime", name="ck_study_sessions_end_after_start"
        ),
        Index(
            "ix_study_sessions_tenant_teacher_time",
            "tenant_id",
            "teacher_id",
            "start_datetime",
        ),
        Index(
            "ix_study_sessions_tenant_student_time",
            "tenant_id",
            "student_id",
            "start_datetime",
        ),
        Index("ix_study_sessions_tenant_status", "tenant_id", "status"),
        Index("ix_study_sessions_tenant_classroom_time", "tenant_id", "classroom_id", "start_datetime"),
        
        # --- YARIŞ KORUMASI (Race Condition Guard) ---
        ExcludeConstraint(
            (text("teacher_id"), "="),
            (text("tstzrange(start_datetime, end_datetime)"), "&&"),
            where=text("status <> 'CANCELLED'"),
            using="gist",
            name="ex_study_sessions_teacher_no_overlap",
        ),
        ExcludeConstraint(
            (text("student_id"), "="),
            (text("tstzrange(start_datetime, end_datetime)"), "&&"),
            where=text("status <> 'CANCELLED'"),
            using="gist",
            name="ex_study_sessions_student_no_overlap",
        ),
    )


class StudySessionStudent(TenantIsolatedMixin, Base):
    __tablename__ = "study_session_students"

    tenant_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    session_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    student_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    attendance_status: Mapped[Optional[str]] = mapped_column(String(7))
    attendance_note: Mapped[Optional[str]] = mapped_column(String(500))

    __table_args__ = (
        ForeignKeyConstraint(["tenant_id", "session_id"], ["study_sessions.tenant_id", "study_sessions.id"],
                             ondelete="CASCADE"),
        ForeignKeyConstraint(["tenant_id", "student_id"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"),
        CheckConstraint("attendance_status IN ('present','late','absent','excused')"),
        Index("ix_study_member_student", "tenant_id", "student_id"),
    )


# Birebir etütte öğrenci satırın kendisinde, grupta üye tablosundadır.
member_join = and_(StudySession.tenant_id == StudySessionStudent.tenant_id, StudySession.id == StudySessionStudent.session_id,
                   StudySession.student_id.is_(None))
participant_id = func.coalesce(StudySession.student_id, StudySessionStudent.student_id)
