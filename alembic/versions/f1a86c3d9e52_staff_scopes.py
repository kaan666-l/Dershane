"""Which classes and students a teacher, counsellor or coach is responsible for."""
import sqlalchemy as sa
from alembic import op

revision = "f1a86c3d9e52"
down_revision = "e5c20f7b16d8"
branch_labels = None
depends_on = None

TENANT = "tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid"


def upgrade():
    op.create_table("staff_scopes",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("staff_id", sa.Uuid(), nullable=False),
        sa.Column("everyone", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("classroom_id", sa.Uuid()),
        sa.Column("class_branch", sa.String(20)),
        sa.Column("student_id", sa.Uuid()),
        sa.CheckConstraint("num_nonnulls(classroom_id, class_branch, student_id) + everyone::int = 1",
                           name="ck_staff_scope_one_target"),
        sa.UniqueConstraint("tenant_id", "staff_id", "everyone", "classroom_id", "class_branch", "student_id",
                            name="uq_staff_scope", postgresql_nulls_not_distinct=True),
        sa.ForeignKeyConstraint(["tenant_id", "staff_id"], ["users.tenant_id", "users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id", "student_id"], ["users.tenant_id", "users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id", "classroom_id"], ["classrooms.tenant_id", "classrooms.id"], ondelete="CASCADE"),
    )
    # Nobody loses their students during the upgrade. Staff whose classes cannot be read from the timetable keep the
    # whole institution as an explicit row, which the manager sees and narrows. Staff added later start with nothing.
    # The owner reads every tenant only while row security is not forced. The table locks last until this commits.
    for table in ("users", "class_schedules"):
        op.execute(f"ALTER TABLE public.{table} NO FORCE ROW LEVEL SECURITY")
    # Compared as text: an installation that starts at fb98e4a2173c adds OGRENCI_KOCU to the type in this transaction,
    # and PostgreSQL refuses a new value as an enum until it is committed.
    op.execute("""
        INSERT INTO public.staff_scopes (tenant_id, staff_id, everyone)
        SELECT u.tenant_id, u.id, true FROM public.users u
        WHERE NOT u.is_deleted AND (u.role::text IN ('REHBERLIKCI', 'OGRENCI_KOCU') OR (u.role::text = 'OGRETMEN' AND NOT EXISTS (
            SELECT FROM public.class_schedules l WHERE l.tenant_id = u.tenant_id AND l.teacher_id = u.id)))
    """)
    for table in ("users", "class_schedules"):
        op.execute(f"ALTER TABLE public.{table} FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE public.staff_scopes ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE public.staff_scopes FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY tenant_scope ON public.staff_scopes USING ({TENANT}) WITH CHECK ({TENANT})")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON public.staff_scopes TO dershane_app")


def downgrade():
    op.drop_table("staff_scopes")
