"""Practice exam results and traceable guidance decisions."""
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from alembic import op

revision = "d33904af66d1"
down_revision = "df76b39482c1"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("practice_exams",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("student_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(100), nullable=False),
        sa.Column("exam_date", sa.Date(), nullable=False),
        sa.Column("topics", JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("clock_timestamp()")),
        sa.ForeignKeyConstraint(["tenant_id", "student_id"], ["users.tenant_id", "users.id"]),
        sa.UniqueConstraint("tenant_id", "student_id", "exam_date", "title"),
        sa.UniqueConstraint("tenant_id", "student_id", "id"),
    )
    op.execute("ALTER TABLE public.practice_exams ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE public.practice_exams FORCE ROW LEVEL SECURITY")
    op.execute("""CREATE POLICY tenant_scope ON public.practice_exams
        USING (tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid)
        WITH CHECK (tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid)""")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON public.practice_exams TO dershane_app")
    op.add_column("student_risk_logs", sa.Column("exam_id", sa.Uuid(), unique=True))
    op.add_column("student_risk_logs", sa.Column("resolution", sa.String(500)))
    op.add_column("student_risk_logs", sa.Column("resolved_by", sa.Uuid()))
    op.add_column("student_risk_logs", sa.Column("resolved_at", sa.DateTime(timezone=True)))
    op.create_foreign_key("fk_risk_exam", "student_risk_logs", "practice_exams",
                          ["tenant_id", "student_id", "exam_id"], ["tenant_id", "student_id", "id"])
    op.create_foreign_key("fk_risk_resolver", "student_risk_logs", "users",
                          ["tenant_id", "resolved_by"], ["tenant_id", "id"])


def downgrade():
    op.drop_constraint("fk_risk_resolver", "student_risk_logs")
    op.drop_constraint("fk_risk_exam", "student_risk_logs")
    for name in ("resolved_at", "resolved_by", "resolution", "exam_id"):
        op.drop_column("student_risk_logs", name)
    op.drop_table("practice_exams")
