"""Require independent review of quality-gate relaxation.

Revision ID: 20261010_0122
Revises: 20261010_0121
"""
from alembic import op
import sqlalchemy as sa

revision = "20261010_0122"
down_revision = "20261010_0121"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tenant_decision_input_policy_changes",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(128), sa.ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("base_policy_json", sa.JSON(), nullable=False),
        sa.Column("base_policy_hash", sa.String(64), nullable=False),
        sa.Column("base_policy_version", sa.Integer(), nullable=False),
        sa.Column("base_tenant_row_version", sa.Integer(), nullable=False),
        sa.Column("candidate_policy_json", sa.JSON(), nullable=False),
        sa.Column("candidate_policy_hash", sa.String(64), nullable=False),
        sa.Column("change_reason", sa.Text(), nullable=False),
        sa.Column("proposal_hash", sa.String(64), nullable=False),
        sa.Column("created_by", sa.String(128), nullable=False),
        sa.Column("created_by_name", sa.String(128), nullable=False),
        sa.Column("reviewed_by", sa.String(128), nullable=True),
        sa.Column("reviewed_by_name", sa.String(128), nullable=True),
        sa.Column("review_comment", sa.Text(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("applied_policy_version", sa.Integer(), nullable=True),
        sa.Column("row_version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("status IN ('pending_review', 'approved', 'rejected', 'cancelled')", name="ck_input_policy_change_status"),
        sa.CheckConstraint("reviewed_by IS NULL OR reviewed_by != created_by", name="ck_input_policy_change_four_eyes"),
        sa.CheckConstraint("status NOT IN ('approved', 'rejected') OR (reviewed_by IS NOT NULL AND reviewed_at IS NOT NULL AND review_comment IS NOT NULL)", name="ck_input_policy_change_review_evidence"),
        sa.CheckConstraint("(status = 'approved' AND applied_policy_version IS NOT NULL AND applied_policy_version = base_policy_version + 1) OR (status != 'approved' AND applied_policy_version IS NULL)", name="ck_input_policy_change_applied_version"),
        sa.CheckConstraint("base_policy_version >= 1 AND base_tenant_row_version >= 1 AND row_version >= 1", name="ck_input_policy_change_versions"),
    )
    op.create_index("ix_input_policy_change_tenant_created", "tenant_decision_input_policy_changes", ["tenant_id", "created_at"])
    op.create_index("uq_input_policy_change_pending", "tenant_decision_input_policy_changes", ["tenant_id"], unique=True,
                    sqlite_where=sa.text("status = 'pending_review'"), postgresql_where=sa.text("status = 'pending_review'"))


def downgrade_preflight(connection) -> None:
    if connection.execute(sa.text("SELECT id FROM tenant_decision_input_policy_changes LIMIT 1")).first():
        raise RuntimeError("Cannot downgrade while decision input policy review evidence exists")


def downgrade() -> None:
    downgrade_preflight(op.get_bind())
    op.drop_index("uq_input_policy_change_pending", table_name="tenant_decision_input_policy_changes")
    op.drop_index("ix_input_policy_change_tenant_created", table_name="tenant_decision_input_policy_changes")
    op.drop_table("tenant_decision_input_policy_changes")
