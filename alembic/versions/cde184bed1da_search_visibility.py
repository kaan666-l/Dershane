"""Keep public prefix search optional without changing code-based login."""
from alembic import op
import sqlalchemy as sa

revision = "cde184bed1da"
down_revision = "2c33758ca11e"
branch_labels = None
depends_on = None


def search_function(predicate):
    op.execute(f"""CREATE OR REPLACE FUNCTION public.search_institutions(prefix text)
        RETURNS TABLE(code text, name text)
        LANGUAGE sql STABLE STRICT SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
            SELECT t.subdomain::text, t.name::text FROM public.tenants t
            WHERE t.is_active AND NOT t.is_deleted {predicate} AND length(trim(prefix)) BETWEEN 1 AND 100
              AND nullif(current_setting('app.current_tenant_id', true), '') IS NULL
              AND starts_with(lower(translate(t.name, 'İIı', 'iii')),
                              lower(translate(trim(prefix), 'İIı', 'iii')))
            ORDER BY t.name, t.subdomain LIMIT 10
        $$""")


def upgrade():
    op.add_column("tenants", sa.Column("search_visible", sa.Boolean(), nullable=False, server_default=sa.true()))
    op.execute("GRANT SELECT (search_visible) ON public.tenants TO dershane_lookup")
    search_function("AND t.search_visible")


def downgrade():
    search_function("")
    op.execute("REVOKE SELECT (search_visible) ON public.tenants FROM dershane_lookup")
    op.drop_column("tenants", "search_visible")
