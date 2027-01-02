"""Request counters shared by several servers. Used only when RATE_LIMIT_STORAGE=database."""
import sqlalchemy as sa
from alembic import op

revision = "a7d94e1b6c28"
down_revision = "f1a86c3d9e52"
branch_labels = None
depends_on = None


def upgrade():
    # Counters live for minutes, so they skip the write-ahead log and start empty after a database crash.
    op.create_table("request_counters",
        sa.Column("id", sa.LargeBinary(), primary_key=True),
        sa.Column("hits", sa.Integer(), nullable=False),
        sa.Column("expires", sa.DateTime(timezone=True), nullable=False, index=True),
        sa.CheckConstraint("octet_length(id) = 32", name="ck_request_counter_digest"),
        prefixes=["UNLOGGED"],
    )
    op.execute("ALTER TABLE public.request_counters ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE public.request_counters FORCE ROW LEVEL SECURITY")
    # Requests are counted before the institution is known. Rows hold a keyed digest and a number, no tenant data.
    op.execute("CREATE POLICY every_request ON public.request_counters TO dershane_app USING (true) WITH CHECK (true)")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON public.request_counters TO dershane_app")


def downgrade():
    op.drop_table("request_counters")
