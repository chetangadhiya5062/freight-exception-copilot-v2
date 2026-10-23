"""A document reference is unique per case, not globally, so two cases created from one
scenario can both store its documents and extracted fields (rule 2: evidence refs resolve).

Revision ID: 0006
Revises: 0005
"""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("documents_doc_ref_key", "documents")
    op.create_unique_constraint("uq_documents_case_doc_ref", "documents", ["case_id", "doc_ref"])


def downgrade() -> None:
    # fails if two cases already store the same doc_ref: the global rule cannot be restored then
    op.drop_constraint("uq_documents_case_doc_ref", "documents")
    op.create_unique_constraint("documents_doc_ref_key", "documents", ["doc_ref"])
