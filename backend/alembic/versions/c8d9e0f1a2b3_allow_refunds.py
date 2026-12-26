"""Allow signed refund amounts in the payment ledger."""

from alembic import op

revision = "c8d9e0f1a2b3"
down_revision = "b7c8d9e0f1a2"
branch_labels = None
depends_on = None

AMOUNT = "(data->>'amount_paise')::bigint"
GOVERNMENT = "coalesce((data->>'government_paise')::bigint, 0)"
RECEIPT = f"{AMOUNT} > 0 AND {GOVERNMENT} BETWEEN 0 AND {AMOUNT}"
REFUND = f"{AMOUNT} < 0 AND {GOVERNMENT} BETWEEN {AMOUNT} AND 0"


def replace_payment_constraint(rule: str) -> None:
    op.drop_constraint(op.f("ck_entries_payment"), "entries", type_="check")
    op.execute(
        "ALTER TABLE entries ADD CONSTRAINT ck_entries_payment "
        f"CHECK (kind <> 'payment' OR coalesce(({rule}), false)) NOT VALID"
    )


def upgrade() -> None:
    replace_payment_constraint(
        "CASE WHEN data->'refund' = 'true'::jsonb "
        f"THEN ({REFUND}) ELSE ({RECEIPT}) END"
    )


def downgrade() -> None:
    replace_payment_constraint(RECEIPT)
