"""What a linked parent may see, who checked the link, the emergency contact and the child a notification is about.

Revision ID: d4f19b7c3e60
Revises: c9e27a54b1f3
"""
import sqlalchemy as sa

from alembic import op

revision = "d4f19b7c3e60"
down_revision = "c9e27a54b1f3"
branch_labels = depends_on = None

FILLED = ("notifications", "student_parents", "users", "installments", "contracts", "teacher_notes", "study_sessions",
          "study_session_students", "homework_submissions")


def upgrade():
    # Existing links keep what they could see until now. They stay marked as not checked, so the manager can go through them.
    for name in ("guardian", "payer"):
        op.add_column("student_parents", sa.Column(name, sa.Boolean(), nullable=False, server_default=sa.true()))
    op.add_column("student_parents", sa.Column("relation", sa.String(10)))
    op.add_column("student_parents", sa.Column("verified_at", sa.DateTime(timezone=True)))
    op.add_column("student_parents", sa.Column("verified_by", sa.Uuid()))
    op.create_foreign_key("fk_sp_verifier_same_tenant", "student_parents", "users", ["tenant_id", "verified_by"], ["tenant_id", "id"])
    op.create_check_constraint("ck_sp_rights", "student_parents", "is_deleted OR guardian OR payer")
    op.create_check_constraint("ck_sp_relation", "student_parents", "relation IN ('anne', 'baba', 'vasi', 'diger')")
    op.add_column("student_profiles", sa.Column("emergency_name", sa.String(120)))
    op.add_column("student_profiles", sa.Column("emergency_phone", sa.String(255)))

    op.add_column("notifications", sa.Column("student_id", sa.Uuid()))
    op.create_foreign_key("fk_notifications_student_same_tenant", "notifications", "users",
                          ["tenant_id", "student_id"], ["tenant_id", "id"], ondelete="CASCADE")
    # The owner reads every tenant only while row security is not forced. The table locks last until this commits.
    for table in FILLED:
        op.execute(f"ALTER TABLE public.{table} NO FORCE ROW LEVEL SECURITY")
    # Siblings may share a study session. The message starts with the first name, and the longest one that fits is right.
    op.execute("""
        UPDATE public.notifications n SET student_id = (
            SELECT c.student_id FROM public.installments i JOIN public.contracts c ON c.tenant_id = i.tenant_id AND c.id = i.contract_id
             WHERE i.tenant_id = n.tenant_id AND i.id = n.reference_id
            UNION ALL
            SELECT t.student_id FROM public.teacher_notes t WHERE t.tenant_id = n.tenant_id AND t.id = n.reference_id
            UNION ALL
            (SELECT p.student_id FROM public.student_parents p JOIN public.users s ON s.tenant_id = p.tenant_id AND s.id = p.student_id
              WHERE p.tenant_id = n.tenant_id AND p.parent_id = n.user_id AND (
                EXISTS (SELECT FROM public.homework_submissions h
                         WHERE h.tenant_id = n.tenant_id AND h.homework_id = n.reference_id AND h.student_id = p.student_id)
                OR EXISTS (SELECT FROM public.study_sessions e LEFT JOIN public.study_session_students m
                                  ON m.tenant_id = e.tenant_id AND m.session_id = e.id
                            WHERE e.tenant_id = n.tenant_id AND e.id = n.reference_id AND p.student_id IN (e.student_id, m.student_id)))
              ORDER BY starts_with(n.message, s.first_name || ' ') DESC, length(s.first_name) DESC, p.student_id LIMIT 1)
            LIMIT 1)
        FROM public.users u
        WHERE u.tenant_id = n.tenant_id AND u.id = n.user_id AND u.role::text = 'VELI' AND n.reference_id IS NOT NULL
    """)
    for table in FILLED:
        op.execute(f"ALTER TABLE public.{table} FORCE ROW LEVEL SECURITY")


def downgrade():
    op.drop_constraint("fk_notifications_student_same_tenant", "notifications", type_="foreignkey")
    op.drop_column("notifications", "student_id")
    for name in ("emergency_phone", "emergency_name"):
        op.drop_column("student_profiles", name)
    op.drop_constraint("fk_sp_verifier_same_tenant", "student_parents", type_="foreignkey")
    for name in ("ck_sp_relation", "ck_sp_rights"):
        op.drop_constraint(name, "student_parents", type_="check")
    for name in ("verified_by", "verified_at", "relation", "payer", "guardian"):
        op.drop_column("student_parents", name)
