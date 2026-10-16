"""Rate origin: one nullable origin per row, and the overlap exclusion per (code, origin).

Revision ID: 0002
Revises: 0001
"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # NULL means all origins. A rate with N origins is stored as N rows.
    op.add_column("rates", sa.Column("origin", sa.Text))
    op.create_check_constraint(
        "ck_rates_origin", "rates", "origin IS NULL OR origin ~ '^[A-Z]{2}$'"
    )
    op.drop_constraint("ex_rates_no_overlap", "rates")
    op.execute(
        "ALTER TABLE rates ADD CONSTRAINT ex_rates_no_overlap EXCLUDE USING gist "
        "(code WITH =, (coalesce(origin, '')) WITH =, "
        "daterange(valid_from, valid_to, '[]') WITH &&)"
    )


def downgrade() -> None:
    # Fails loudly if origin-split rows overlap: they cannot be represented without origin.
    op.drop_constraint("ex_rates_no_overlap", "rates")
    op.drop_constraint("ck_rates_origin", "rates")
    op.drop_column("rates", "origin")
    op.execute(
        "ALTER TABLE rates ADD CONSTRAINT ex_rates_no_overlap EXCLUDE USING gist "
        "(code WITH =, daterange(valid_from, valid_to, '[]') WITH &&)"
    )
