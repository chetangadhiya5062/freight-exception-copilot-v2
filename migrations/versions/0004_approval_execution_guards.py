"""Approval and execution guards: one decision per proposal action, and one execution per
approval, so a second idempotency key cannot write the same approved action twice.

Revision ID: 0004
Revises: 0003
"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_approvals_proposal_action", "approvals", ["proposal_id", "action_index"]
    )
    op.create_unique_constraint("uq_executions_approval_id", "executions", ["approval_id"])


def downgrade() -> None:
    op.drop_constraint("uq_executions_approval_id", "executions")
    op.drop_constraint("uq_approvals_proposal_action", "approvals")
