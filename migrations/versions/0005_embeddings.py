"""Embeddings for the vector baseline (M10.2, ADR-025): the pgvector extension, and one stored
vector per leaf and per ruling for each model digest.

Revision ID: 0005
Revises: 0004
"""

import sqlalchemy as sa
from alembic import op

from freight_exceptions.orm import Vector

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

VECTOR_DIM = 768  # frozen here; orm.VECTOR_DIM must match (compare_metadata test)

TABLES = (("leaf_embeddings", "code"), ("query_embeddings", "ruling"))


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    for table, key in TABLES:
        op.create_table(
            table,
            sa.Column(key, sa.Text, primary_key=True),
            sa.Column("model_digest", sa.Text, primary_key=True),
            sa.Column("model", sa.Text, nullable=False),
            sa.Column("dim", sa.Integer, nullable=False),
            sa.Column("text_sha256", sa.CHAR(64), nullable=False),
            sa.Column("embedding", Vector(VECTOR_DIM), nullable=False),
            sa.CheckConstraint(f"dim = {VECTOR_DIM}", name=f"ck_{table}_dim"),
        )


def downgrade() -> None:
    # The extension stays: the image provides it and dropping it is not this revision's business.
    for table, _ in reversed(TABLES):
        op.drop_table(table)
