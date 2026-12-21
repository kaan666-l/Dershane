"""Enforce tenant RLS and restrict pre-authentication lookup to tenant IDs.

Provision the two non-owner roles via migrations/setup_runtime.sql first.
"""
from alembic import op

revision = "d621c30f842a"
down_revision = "fb98e4a2173c"
branch_labels = None
depends_on = None

TABLES = (
    "tenants", "users", "student_profiles", "teacher_profiles", "student_parents",
    "classrooms", "contracts", "installments", "device_tokens", "notifications",
    "homeworks", "homework_submissions", "teacher_availabilities", "teacher_leaves",
    "tenant_holidays",
)
# The previous revision already enforces both policies on study data.
APP_TABLES = ", ".join(f"public.{t}" for t in (*TABLES, "study_sessions", "study_session_students"))
GUC = "nullif(current_setting('app.current_tenant_id', true), '')::uuid"


def upgrade():
    for table in TABLES:
        column = "id" if table == "tenants" else "tenant_id"
        op.execute(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE public.{table} FORCE ROW LEVEL SECURITY")
        op.execute(f"""
            CREATE POLICY tenant_scope ON public.{table}
            USING ({column} = {GUC}) WITH CHECK ({column} = {GUC})
        """)

    # No login or membership for the lookup owner. No access to hashes, SMTP or profile data.
    op.execute("GRANT SELECT (tenant_id, email, is_deleted) ON public.users TO dershane_lookup")
    op.execute("""GRANT SELECT (id, subdomain, domain, is_active, is_deleted)
                  ON public.tenants TO dershane_lookup""")
    op.execute(f"""CREATE POLICY login_candidates ON public.users FOR SELECT TO dershane_lookup
                   USING (NOT is_deleted AND {GUC} IS NULL)""")
    op.execute(f"""CREATE POLICY active_directory ON public.tenants FOR SELECT TO dershane_lookup
                   USING (is_active AND NOT is_deleted AND {GUC} IS NULL)""")
    op.execute("""
        CREATE FUNCTION public.login_tenants(address text, code text) RETURNS SETOF uuid
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
            SELECT u.tenant_id FROM public.users u JOIN public.tenants t ON t.id = u.tenant_id
            WHERE u.email = address AND (code IS NULL OR t.subdomain = code)
              AND NOT u.is_deleted AND t.is_active AND NOT t.is_deleted
              AND nullif(current_setting('app.current_tenant_id', true), '') IS NULL
            LIMIT 2
        $$
    """)
    op.execute("""
        CREATE FUNCTION public.tenant_for_host(hostname text) RETURNS uuid
        LANGUAGE sql STABLE STRICT SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
            SELECT t.id FROM public.tenants t
            WHERE (t.domain = hostname OR t.subdomain = split_part(hostname, '.', 1))
              AND t.is_active AND NOT t.is_deleted
              AND nullif(current_setting('app.current_tenant_id', true), '') IS NULL
            ORDER BY (t.domain = hostname) DESC NULLS LAST LIMIT 1
        $$
    """)
    for signature in ("login_tenants(text,text)", "tenant_for_host(text)"):
        op.execute(f"REVOKE ALL ON FUNCTION public.{signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION public.{signature} TO dershane_app")
        op.execute(f"ALTER FUNCTION public.{signature} OWNER TO dershane_lookup")
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {APP_TABLES} TO dershane_app")


def downgrade():
    op.execute(f"REVOKE SELECT, INSERT, UPDATE, DELETE ON {APP_TABLES} FROM dershane_app")
    op.execute("DROP FUNCTION public.tenant_for_host(text)")
    op.execute("DROP FUNCTION public.login_tenants(text,text)")
    op.execute("DROP POLICY active_directory ON public.tenants")
    op.execute("DROP POLICY login_candidates ON public.users")
    op.execute("REVOKE SELECT (tenant_id, email, is_deleted) ON public.users FROM dershane_lookup")
    op.execute("""REVOKE SELECT (id, subdomain, domain, is_active, is_deleted)
                  ON public.tenants FROM dershane_lookup""")
    for table in reversed(TABLES):
        op.execute(f"DROP POLICY tenant_scope ON public.{table}")
        op.execute(f"ALTER TABLE public.{table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE public.{table} DISABLE ROW LEVEL SECURITY")
