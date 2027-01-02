"""
Kullanıcı, Tenant, Profil ve Veli Modelleri, user.py
================================================================
COMPOSITE FOREIGN KEY DESENİ
`users` tablosunda tekil PK (`id`) yanında `(tenant_id, id)` üzerinde de
bir UNIQUE kısıtlaması var. Bu sayede ilişkili tablolar SADECE AYNI TENANT'A 
ait kayıtları referans alabilir.
"""

from __future__ import annotations

import enum
import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
    and_,
    DateTime,
    Integer,
    true,
)
from sqlalchemy import Enum as SAEnum
from sqlalchemy.dialects.postgresql import UUID as PGUUID, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship, validates

from .base import Base, TenantIsolatedMixin, TimestampMixin
from ..security import EncryptedTCNo, hash_tc_no
from ..core.security_types import EncryptedString  # 🔒 Yeni şifreleme tipimiz


class UserRole(str, enum.Enum):
    MUDUR = "MUDUR"                    # Dershane müdürü / kurum yöneticisi
    OGRETMEN = "OGRETMEN"              # Öğretmen
    REHBERLIKCI = "REHBERLIKCI"        # Rehberlik öğretmeni
    OGRENCI = "OGRENCI"                # Öğrenci
    VELI = "VELI"                      # Veli
    OGRENCI_KOCU = "OGRENCI_KOCU"      # Öğrenci Kocu / Mentor


class SubscriptionPlan(str, enum.Enum):
    FREE = "FREE"
    PRO = "PRO"
    ENTERPRISE = "ENTERPRISE"


class Tenant(TimestampMixin, Base):
    """Beyaz etiket (white-label) ve Abonelik destekli her bir dershane müşterisi."""
    __tablename__ = "tenants"

    id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    search_visible: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    subdomain: Mapped[str] = mapped_column(String(63), nullable=False, unique=True, index=True)
    domain: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, unique=True, index=True) 
    
    preferences: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default="{}")
    logo_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    primary_color: Mapped[Optional[str]] = mapped_column(String(7), nullable=True)  # #RRGGBB
    
    subscription_plan: Mapped[SubscriptionPlan] = mapped_column(
        SAEnum(SubscriptionPlan, name="subscription_plan", native_enum=True),
        default=SubscriptionPlan.FREE,
        nullable=False,
    )
    max_students: Mapped[int] = mapped_column(nullable=False, default=100)
    max_teachers: Mapped[int] = mapped_column(nullable=False, default=10)
    subscription_ends_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    
    # --- SMTP AYARLARI (Şifre Alanı Şifrelendi 🔒) ---
    smtp_server: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    smtp_port: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    smtp_username: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    smtp_password: Mapped[Optional[str]] = mapped_column(EncryptedString, nullable=True)  # 🔒 Şifrelendi
    smtp_from_email: Mapped[Optional[str]] = mapped_column(String(320), nullable=True)
    
    custom_css: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)

    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")

    __table_args__ = (
        CheckConstraint(
            "primary_color IS NULL OR primary_color ~ '^#[0-9A-Fa-f]{6}$'",
            name="ck_tenants_primary_color_hex",
        ),
    )

    users: Mapped[list["User"]] = relationship(back_populates="tenant", cascade="all, delete-orphan")


class User(TimestampMixin, TenantIsolatedMixin, Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False, index=True
    )

    tc_no: Mapped[Optional[str]] = mapped_column(EncryptedTCNo, nullable=True)
    tc_no_hash: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)

    first_name: Mapped[str] = mapped_column(String(100), nullable=False)
    last_name: Mapped[str] = mapped_column(String(100), nullable=False)
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    
    # 🔒 Telefon Numarası KVKK Kapsamında Şifrelendi
    phone: Mapped[Optional[str]] = mapped_column(EncryptedString, nullable=True)
    
    email_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    session_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[UserRole] = mapped_column(SAEnum(UserRole, name="user_role", native_enum=True), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    
    fcm_token: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    left_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))    # Hesap kapandı. Saklama süresi buradan sayılır.
    erased_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))  # Verileri silindi. Hesap bir daha açılamaz.

    tenant: Mapped["Tenant"] = relationship(back_populates="users")

    # Profil İlişkileri
    student_profile: Mapped[Optional["StudentProfile"]] = relationship(
        back_populates="user",
        primaryjoin=lambda: and_(User.tenant_id == StudentProfile.tenant_id, User.id == StudentProfile.user_id),
        foreign_keys=lambda: [StudentProfile.tenant_id, StudentProfile.user_id],
        uselist=False,
        cascade="all, delete-orphan",
    )
    teacher_profile: Mapped[Optional["TeacherProfile"]] = relationship(
        back_populates="user",
        primaryjoin=lambda: and_(User.tenant_id == TeacherProfile.tenant_id, User.id == TeacherProfile.user_id),
        foreign_keys=lambda: [TeacherProfile.tenant_id, TeacherProfile.user_id],
        uselist=False,
        cascade="all, delete-orphan",
    )

    children: Mapped[list["User"]] = relationship(
        "User",
        secondary="student_parents",
        primaryjoin="and_(User.tenant_id == StudentParent.tenant_id, User.id == StudentParent.parent_id)",
        secondaryjoin="and_(User.tenant_id == StudentParent.tenant_id, User.id == StudentParent.student_id)",
        viewonly=True,
    )
    parents: Mapped[list["User"]] = relationship(
        "User",
        secondary="student_parents",
        primaryjoin="and_(User.tenant_id == StudentParent.tenant_id, User.id == StudentParent.student_id)",
        secondaryjoin="and_(User.tenant_id == StudentParent.tenant_id, User.id == StudentParent.parent_id)",
        viewonly=True,
    )

    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_users_tenant_id_id"),
        UniqueConstraint("tenant_id", "email", name="uq_users_tenant_email"),
        UniqueConstraint("tenant_id", "tc_no_hash", name="uq_users_tenant_tc_no_hash"),
        Index("ix_users_tenant_role", "tenant_id", "role"),
    )

    @validates("tc_no")
    def _sync_tc_no_hash(self, key: str, value: Optional[str]) -> Optional[str]:
        self.tc_no_hash = hash_tc_no(value) if value else None
        return value

    @validates("email")
    def _normalize_email(self, key: str, value: str) -> str:
        return value.strip().lower()


class StudentParent(TimestampMixin, TenantIsolatedMixin, Base):
    """Öğrenci ve Veli arasındaki Çok-a-Çok (N:N) ilişki tablosu."""
    __tablename__ = "student_parents"

    id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    student_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    parent_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    relation: Mapped[Optional[str]] = mapped_column(String(10))
    guardian: Mapped[bool] = mapped_column(default=True, server_default=true())  # Ders, yoklama, ödev, deneme ve notlar.
    payer: Mapped[bool] = mapped_column(default=True, server_default=true())  # Sözleşme ve taksitler.
    verified_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))  # Boşsa bağı kimse kontrol etmedi.
    verified_by: Mapped[Optional[uuid.UUID]] = mapped_column(PGUUID(as_uuid=True))

    __table_args__ = (
        ForeignKeyConstraint(["tenant_id", "verified_by"], ["users.tenant_id", "users.id"], name="fk_sp_verifier_same_tenant"),
        CheckConstraint("is_deleted OR guardian OR payer", name="ck_sp_rights"),
        CheckConstraint("relation IN ('anne', 'baba', 'vasi', 'diger')", name="ck_sp_relation"),
        ForeignKeyConstraint(
            ["tenant_id", "student_id"],
            ["users.tenant_id", "users.id"],
            ondelete="CASCADE",
            name="fk_sp_student_same_tenant",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "parent_id"],
            ["users.tenant_id", "users.id"],
            ondelete="CASCADE",
            name="fk_sp_parent_same_tenant",
        ),
        UniqueConstraint("tenant_id", "student_id", "parent_id", name="uq_student_parent"),
        Index("ix_student_parents_parent_id", "parent_id"),
        Index("ix_student_parents_student_id", "student_id"),
    )


class StudentProfile(TimestampMixin, TenantIsolatedMixin, Base):
    __tablename__ = "student_profiles"

    user_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    
    classroom_id: Mapped[Optional[uuid.UUID]] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    class_branch: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    class_since: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))  # Boşsa kayıttan beri. Öncekiler class_stays'te.
    standing: Mapped[Optional[str]] = mapped_column(String(9))  # Hesabı kapalı öğrenci mezun mu, ayrıldı mı, dondurdu mu.
    student_number: Mapped[Optional[str]] = mapped_column(String(20))  # Kurumun verdiği numara, kurum içinde tektir.
    target_university: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    target_department: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    # Hesabı ve hiçbir kayda erişimi olmayan, yalnız acil durumda aranacak kişi.
    emergency_name: Mapped[Optional[str]] = mapped_column(String(120))
    emergency_phone: Mapped[Optional[str]] = mapped_column(EncryptedString(255))

    user: Mapped["User"] = relationship(
        back_populates="student_profile",
        primaryjoin=lambda: and_(StudentProfile.tenant_id == User.tenant_id, StudentProfile.user_id == User.id),
        foreign_keys=lambda: [StudentProfile.tenant_id, StudentProfile.user_id],
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["users.tenant_id", "users.id"],
            ondelete="CASCADE",
            name="fk_student_profiles_user_same_tenant",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "classroom_id"],
            ["classrooms.tenant_id", "classrooms.id"],
            ondelete="SET NULL",
            name="fk_student_profiles_classroom_same_tenant",
        ),
        UniqueConstraint("tenant_id", "user_id", name="uq_student_profiles_tenant_user"),
        UniqueConstraint("tenant_id", "student_number", name="uq_student_profiles_tenant_number"),
        Index("ix_student_profiles_tenant_class", "tenant_id", "class_branch"),
    )


class TeacherProfile(TimestampMixin, TenantIsolatedMixin, Base):
    __tablename__ = "teacher_profiles"

    user_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    branch: Mapped[str] = mapped_column(String(100), nullable=False)

    user: Mapped["User"] = relationship(
        back_populates="teacher_profile",
        primaryjoin=lambda: and_(TeacherProfile.tenant_id == User.tenant_id, TeacherProfile.user_id == User.id),
        foreign_keys=lambda: [TeacherProfile.tenant_id, TeacherProfile.user_id],
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["users.tenant_id", "users.id"],
            ondelete="CASCADE",
            name="fk_teacher_profiles_user_same_tenant",
        ),
        UniqueConstraint("tenant_id", "user_id", name="uq_teacher_profiles_tenant_user"),
    )