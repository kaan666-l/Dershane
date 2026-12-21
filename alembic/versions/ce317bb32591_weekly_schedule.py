"""Weekly lessons, coaching sessions and public institution name lookup."""
import sqlalchemy as sa
from alembic import op

revision = "ce317bb32591"
down_revision = "db45ec01a78f"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "class_schedules",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("tenant_id", sa.Uuid, sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("classroom_id", sa.Uuid, nullable=False),
        sa.Column("teacher_id", sa.Uuid, nullable=False),
        sa.Column("subject", sa.String(200), nullable=False),
        sa.Column("day_of_week", sa.SmallInteger, nullable=False),
        sa.Column("start_time", sa.Time, nullable=False),
        sa.Column("end_time", sa.Time, nullable=False),
        sa.CheckConstraint("day_of_week BETWEEN 0 AND 6 AND start_time < end_time"),
        sa.ForeignKeyConstraint(["tenant_id", "classroom_id"], ["classrooms.tenant_id", "classrooms.id"]),
        sa.ForeignKeyConstraint(["tenant_id", "teacher_id"], ["users.tenant_id", "users.id"]),
    )
    op.execute("ALTER TABLE public.class_schedules ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE public.class_schedules FORCE ROW LEVEL SECURITY")
    op.execute("""CREATE POLICY tenant_scope ON public.class_schedules
        USING (tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid)
        WITH CHECK (tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid)""")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON public.class_schedules TO dershane_app")
    op.add_column("study_sessions", sa.Column("is_coaching", sa.Boolean(), nullable=False, server_default=sa.false()))

    op.execute("GRANT SELECT (name) ON public.tenants TO dershane_lookup")
    # starts_with treats %, _ and backslashes literally, unlike LIKE.
    op.execute("""CREATE FUNCTION public.search_institutions(prefix text)
        RETURNS TABLE(code text, name text)
        LANGUAGE sql STABLE STRICT SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
            SELECT t.subdomain::text, t.name::text FROM public.tenants t
            WHERE t.is_active AND NOT t.is_deleted AND length(trim(prefix)) BETWEEN 1 AND 100
              AND nullif(current_setting('app.current_tenant_id', true), '') IS NULL
              AND starts_with(lower(translate(t.name, 'İIı', 'iii')),
                              lower(translate(trim(prefix), 'İIı', 'iii')))
            ORDER BY t.name, t.subdomain LIMIT 10
        $$""")
    op.execute("REVOKE ALL ON FUNCTION public.search_institutions(text) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION public.search_institutions(text) TO dershane_app")
    op.execute("ALTER FUNCTION public.search_institutions(text) OWNER TO dershane_lookup")


def downgrade():
    op.execute("DROP FUNCTION public.search_institutions(text)")
    op.execute("REVOKE SELECT (name) ON public.tenants FROM dershane_lookup")
    op.drop_column("study_sessions", "is_coaching")
    op.drop_table("class_schedules")
