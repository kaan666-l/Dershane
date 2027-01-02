"""The weekly timetable gets a first and a last day, and a new one is prepared as a draft."""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "c9e25d7a4b63"
down_revision = "b7f49c2e8a15"
branch_labels = None
depends_on = None

TENANT = "tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid"


def upgrade():
    op.add_column("class_schedules", sa.Column("starts_on", sa.Date()))
    op.add_column("class_schedules", sa.Column("ends_on", sa.Date()))
    op.create_check_constraint("ck_class_schedules_days", "class_schedules", "starts_on < ends_on")
    op.create_table("timetable_drafts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("lessons", JSONB(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("actor_id", sa.Uuid(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", name="uq_timetable_drafts_tenant"),
        sa.CheckConstraint("jsonb_typeof(lessons) = 'array'", name="ck_timetable_drafts_lessons"),
        sa.ForeignKeyConstraint(["tenant_id", "actor_id"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"))
    op.execute("ALTER TABLE public.timetable_drafts ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE public.timetable_drafts FORCE ROW LEVEL SECURITY")
    op.execute(f"CREATE POLICY tenant_scope ON public.timetable_drafts USING ({TENANT}) WITH CHECK ({TENANT})")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON public.timetable_drafts TO dershane_app")


def downgrade():
    op.drop_table("timetable_drafts")
    # Without the days a lesson that has ended would come back, and one that has not begun would start at once.
    # The timetable of today stays.
    op.execute("ALTER TABLE public.class_schedules NO FORCE ROW LEVEL SECURITY")
    op.execute("DELETE FROM public.class_schedules WHERE ends_on <= current_date OR starts_on > current_date")
    op.execute("ALTER TABLE public.class_schedules FORCE ROW LEVEL SECURITY")
    op.drop_column("class_schedules", "ends_on")
    op.drop_column("class_schedules", "starts_on")
