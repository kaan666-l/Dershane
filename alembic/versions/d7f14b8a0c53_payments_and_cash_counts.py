"""An append-only list of collected and taken back payments, and the count of the cash box at the end of the day."""
import sqlalchemy as sa
from alembic import op

revision = "d7f14b8a0c53"
down_revision = "c6e03a7f9b42"
branch_labels = None
depends_on = None

TENANT = "tenant_id = nullif(current_setting('app.current_tenant_id', true), '')::uuid"


def upgrade():
    op.create_table("payments",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("position", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("installment_id", sa.Uuid(), nullable=False),
        sa.Column("amount", sa.Numeric(10, 2), nullable=False),
        sa.Column("method", sa.String(15)),
        sa.Column("reference", sa.String(255)),
        sa.Column("paid_on", sa.Date(), nullable=False),
        sa.Column("reason", sa.String(300)),
        sa.Column("reverses_id", sa.Uuid()),
        sa.Column("request_id", sa.Uuid()),
        sa.Column("actor_id", sa.Uuid()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("clock_timestamp()")),
        sa.CheckConstraint("method IN ('CASH', 'BANK_TRANSFER', 'CREDIT_CARD', 'PROMISSORY_NOTE')", name="ck_payment_method"),
        sa.CheckConstraint("amount <> 0 AND (amount < 0) = (reverses_id IS NOT NULL) AND (amount < 0) = (reason IS NOT NULL)",
                           name="ck_payment_reversal"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_payments_tenant_id_id"),
        sa.UniqueConstraint("tenant_id", "position", name="uq_payments_position"),
        sa.UniqueConstraint("tenant_id", "reverses_id", name="uq_payments_reversed_once"),
        sa.UniqueConstraint("tenant_id", "request_id", name="uq_payments_request"),
        sa.ForeignKeyConstraint(["tenant_id", "installment_id"], ["installments.tenant_id", "installments.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["tenant_id", "actor_id"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["tenant_id", "reverses_id"], ["payments.tenant_id", "payments.id"]))
    op.create_index("ix_payments_installment", "payments", ["tenant_id", "installment_id"])
    # The owner reads every tenant only while row security is not forced. The table lock lasts until this commits.
    op.execute("ALTER TABLE public.installments NO FORCE ROW LEVEL SECURITY")
    op.execute("""
        INSERT INTO public.payments (tenant_id, installment_id, amount, method, reference, paid_on, actor_id, created_at)
        SELECT tenant_id, id, amount, payment_method::text, payment_provider_ref,
               coalesce(paid_at, (updated_at AT TIME ZONE 'Europe/Istanbul')::date), approved_by_id, updated_at
        FROM public.installments WHERE status::text = 'PAID' AND NOT is_deleted AND amount > 0 ORDER BY updated_at, id
    """)
    op.execute("ALTER TABLE public.installments FORCE ROW LEVEL SECURITY")

    op.create_table("cash_counts",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("through", sa.BigInteger(), nullable=False),
        *(sa.Column(name, sa.Numeric(12, 2), nullable=False)
          for name in ("opening", "cash_in", "cash_out", "counted", "handed_over", "transfers", "notes")),
        sa.Column("explanation", sa.String(500)),
        sa.Column("actor_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("clock_timestamp()")),
        sa.CheckConstraint("number > 0 AND opening >= 0 AND cash_in >= 0 AND cash_out >= 0 AND handed_over BETWEEN 0 AND counted",
                           name="ck_cash_count_amounts"),
        sa.CheckConstraint("counted = opening + cash_in - cash_out OR explanation IS NOT NULL", name="ck_cash_count_explained"),
        sa.UniqueConstraint("tenant_id", "number", name="uq_cash_count_number"),
        sa.ForeignKeyConstraint(["tenant_id", "actor_id"], ["users.tenant_id", "users.id"], ondelete="RESTRICT"))

    for table in ("payments", "cash_counts"):
        op.execute(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE public.{table} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY tenant_scope ON public.{table} USING ({TENANT}) WITH CHECK ({TENANT})")
    # A payment is never rewritten. It goes away only with the contract records of its student.
    op.execute("REVOKE ALL ON public.payments FROM dershane_app")
    op.execute("GRANT SELECT, INSERT, DELETE ON public.payments TO dershane_app")
    # A count is never rewritten and never removed. Same rule as security_events.
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON public.cash_counts TO dershane_app")
    op.execute("CREATE POLICY immutable ON public.cash_counts AS RESTRICTIVE FOR UPDATE WITH CHECK (false)")
    op.execute("CREATE POLICY retain ON public.cash_counts AS RESTRICTIVE FOR DELETE USING (false)")


def downgrade():
    op.drop_table("cash_counts")
    op.drop_table("payments")
