"""The classes a student was in before, and whether someone without an account graduated, left or paused."""
import sqlalchemy as sa
from alembic import op

revision = "f5b81d3a6c94"
down_revision = "e2a95c7d1f36"
branch_labels = None
depends_on = None

TENANT = "tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid"


def upgrade():
    op.add_column("student_profiles", sa.Column("class_since", sa.DateTime(timezone=True)))
    op.add_column("student_profiles", sa.Column("standing", sa.String(9)))
    op.create_check_constraint("ck_student_profiles_standing", "student_profiles", "standing IN ('graduated', 'left', 'paused')")
    op.create_table("class_stays",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("student_id", sa.Uuid(), nullable=False),
        sa.Column("classroom_id", sa.Uuid()),
        sa.Column("class_name", sa.String(100)),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("outcome", sa.String(9), nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=False),
        sa.CheckConstraint("outcome IN ('moved', 'graduated', 'left', 'paused')", name="ck_class_stays_outcome"),
        sa.CheckConstraint("ended_at >= started_at", name="ck_class_stays_order"),
        sa.ForeignKeyConstraint(["tenant_id", "student_id"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["tenant_id", "actor_id"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"))
    op.create_index("ix_class_stays_student", "class_stays", ["tenant_id", "student_id", "ended_at"])
    op.create_index("ix_class_stays_room", "class_stays", ["tenant_id", "classroom_id", "ended_at"])
    op.execute("ALTER TABLE public.class_stays ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE public.class_stays FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY tenant_scope ON public.class_stays USING ({TENANT}) WITH CHECK ({TENANT})")
    # Where somebody was is never rewritten. It goes away only with the data of the person.
    op.execute("REVOKE ALL ON public.class_stays FROM dershane_app")
    op.execute("GRANT SELECT, INSERT, DELETE ON public.class_stays TO dershane_app")


def downgrade():
    op.drop_table("class_stays")
    op.drop_constraint("ck_student_profiles_standing", "student_profiles")
    op.drop_column("student_profiles", "standing")
    op.drop_column("student_profiles", "class_since")
