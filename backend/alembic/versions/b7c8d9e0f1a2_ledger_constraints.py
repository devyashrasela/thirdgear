"""Guard the money ledger: valid amounts, unique payment references and invoice numbers.

Revision ID: b7c8d9e0f1a2
Revises: a1b2c3d4e5f6
Create Date: 2026-12-26 18:00:00.000000

The ledger is JSONB in `entries`, so the rules are expression constraints. The
checks are NOT VALID: they apply to new and changed rows without failing on old
ones. The unique indexes do read old rows and will fail if duplicates exist.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "b7c8d9e0f1a2"
down_revision: str | Sequence[str] | None = "a1b2c3d4e5f6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

AMOUNT = "(data->>'amount_paise')::bigint"
GOVERNMENT = "coalesce((data->>'government_paise')::bigint, 0)"
GST = "coalesce((data->>'gst_paise')::bigint, 0)"

# A negative charge is only allowed as the reversal of an earlier one.
CHARGE = (
    f"kind <> 'charge' OR coalesce("
    f"({AMOUNT} > 0 AND {GOVERNMENT} >= 0 AND {GST} >= 0 "
    f"AND {GOVERNMENT} + {GST} <= {AMOUNT}) "
    f"OR ({AMOUNT} < 0 AND data->>'reverses' IS NOT NULL), false)"
)
PAYMENT = (
    f"kind <> 'payment' OR coalesce("
    f"{AMOUNT} > 0 AND {GOVERNMENT} >= 0 AND {GOVERNMENT} <= {AMOUNT}, false)"
)


def upgrade() -> None:
    for name, rule in (("ck_entries_charge", CHARGE), ("ck_entries_payment", PAYMENT)):
        op.execute(f"ALTER TABLE entries ADD CONSTRAINT {name} CHECK ({rule}) NOT VALID")
    op.execute(
        "CREATE UNIQUE INDEX uq_entries_payment_reference ON entries "
        "((upper(btrim(data->>'reference')))) "
        "WHERE kind = 'payment' AND coalesce(btrim(data->>'reference'), '') <> ''"
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_entries_invoice_number ON entries "
        "((data->>'number')) WHERE kind = 'invoice'"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uq_entries_invoice_number")
    op.execute("DROP INDEX IF EXISTS uq_entries_payment_reference")
    for name in ("ck_entries_payment", "ck_entries_charge"):
        op.execute(f"ALTER TABLE entries DROP CONSTRAINT IF EXISTS {name}")
