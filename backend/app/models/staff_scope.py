"""Personelin sorumlu olduğu sınıf ve öğrenciler. Her satır tek bir hedef taşır."""
import uuid

from sqlalchemy import Boolean, CheckConstraint, Column, ForeignKey, ForeignKeyConstraint, String, UniqueConstraint, Uuid

from backend.app.database import Base


class StaffScope(Base):
    __tablename__ = "staff_scopes"
    __table_args__ = (
        CheckConstraint("num_nonnulls(classroom_id, class_branch, student_id) + everyone::int = 1",
                        name="ck_staff_scope_one_target"),
        UniqueConstraint("tenant_id", "staff_id", "everyone", "classroom_id", "class_branch", "student_id",
                         name="uq_staff_scope", postgresql_nulls_not_distinct=True),
        ForeignKeyConstraint(["tenant_id", "staff_id"], ["users.tenant_id", "users.id"], ondelete="CASCADE"),
        ForeignKeyConstraint(["tenant_id", "student_id"], ["users.tenant_id", "users.id"], ondelete="CASCADE"),
        ForeignKeyConstraint(["tenant_id", "classroom_id"], ["classrooms.tenant_id", "classrooms.id"], ondelete="CASCADE"),
    )

    id = Column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id = Column(Uuid, ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    staff_id = Column(Uuid, nullable=False)
    everyone = Column(Boolean, nullable=False, default=False)  # Bütün kurum. Ayrı sütundur, boş satır herkesi açmaz.
    classroom_id = Column(Uuid)
    class_branch = Column(String(20))
    student_id = Column(Uuid)
