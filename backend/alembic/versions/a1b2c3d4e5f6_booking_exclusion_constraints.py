"""Add btree_gist booking exclusion constraints and interval check.

Revision ID: a1b2c3d4e5f6
Revises: 9f711c791097
Create Date: 2026-12-26 14:22:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "a1b2c3d4e5f6"
down_revision: str | Sequence[str] | None = "9f711c791097"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ACTIVE_PREDICATE = "status IN ('scheduled', 'in_progress', 'needs_reassignment')"


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
    op.create_check_constraint(
        "ck_bookings_ends_after_starts",
        "bookings",
        "ends_at > starts_at",
    )
    for column in ("instructor_id", "vehicle_id", "learner_id"):
        op.execute(
            f"ALTER TABLE bookings "
            f"ADD CONSTRAINT ex_bookings_{column}_no_overlap "
            f"EXCLUDE USING gist ("
            f"{column} WITH =, "
            f"tstzrange(starts_at, ends_at, '[)') WITH &&"
            f") WHERE ({ACTIVE_PREDICATE})"
        )


def downgrade() -> None:
    for column in ("learner_id", "vehicle_id", "instructor_id"):
        op.execute(
            f"ALTER TABLE bookings "
            f"DROP CONSTRAINT IF EXISTS ex_bookings_{column}_no_overlap"
        )
    op.drop_constraint("ck_bookings_ends_after_starts", "bookings", type_="check")
