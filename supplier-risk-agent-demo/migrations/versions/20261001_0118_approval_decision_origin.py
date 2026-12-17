"""Bind approval cases to immutable tenant decision executions.

Revision ID: 20261001_0118
Revises: 20261001_0117
"""
from alembic import op
import sqlalchemy as sa


revision = "20261001_0118"
down_revision = "20261001_0117"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("decision_executions") as batch:
        batch.create_unique_constraint("uq_decision_execution_tenant_id", ["tenant_id", "id"])
    with op.batch_alter_table("approval_cases") as batch:
        batch.add_column(sa.Column("decision_execution_id", sa.String(36), nullable=True))
        batch.create_unique_constraint("uq_approval_case_decision_execution", ["decision_execution_id"])
        batch.create_foreign_key(
            "fk_approval_case_tenant_decision_execution", "decision_executions",
            ["tenant_id", "decision_execution_id"], ["tenant_id", "id"], ondelete="RESTRICT",
        )


def downgrade() -> None:
    linked = op.get_bind().execute(sa.text(
        "SELECT case_id FROM approval_cases WHERE decision_execution_id IS NOT NULL LIMIT 1"
    )).first()
    if linked:
        raise RuntimeError("Cannot downgrade while approval cases retain decision evidence links")
    with op.batch_alter_table("approval_cases") as batch:
        batch.drop_constraint("fk_approval_case_tenant_decision_execution", type_="foreignkey")
        batch.drop_constraint("uq_approval_case_decision_execution", type_="unique")
        batch.drop_column("decision_execution_id")
    with op.batch_alter_table("decision_executions") as batch:
        batch.drop_constraint("uq_decision_execution_tenant_id", type_="unique")
