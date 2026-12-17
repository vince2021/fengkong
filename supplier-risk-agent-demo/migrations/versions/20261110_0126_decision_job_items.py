"""Persist batch item outcomes without fabricating historical item evidence."""
from alembic import op
import sqlalchemy as sa

revision = "20261110_0126"
down_revision = "20261027_0125"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "decision_job_items",
        sa.Column("job_id", sa.String(36), sa.ForeignKey("decision_jobs.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("item_index", sa.Integer, primary_key=True),
        sa.Column("tenant_id", sa.String(128), nullable=False),
        sa.Column("request_id", sa.String(128), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("assets_hash", sa.String(64), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("result_json", sa.JSON, nullable=False),
        sa.Column("failure_json", sa.JSON, nullable=False),
        sa.Column("outcome_hash", sa.String(64), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("item_index >= 0", name="ck_decision_job_item_index"),
        sa.CheckConstraint("status IN ('pending', 'succeeded', 'failed')", name="ck_decision_job_item_status"),
        sa.CheckConstraint("(status = 'pending' AND completed_at IS NULL AND outcome_hash IS NULL) OR (status != 'pending' AND completed_at IS NOT NULL AND outcome_hash IS NOT NULL)", name="ck_decision_job_item_completion"),
    )
    op.create_index("ix_decision_job_items_tenant_job", "decision_job_items", ["tenant_id", "job_id"])


def downgrade_preflight(connection):
    if connection.execute(sa.text("SELECT job_id FROM decision_job_items LIMIT 1")).first():
        raise RuntimeError("Cannot downgrade while batch item evidence exists")


def downgrade():
    downgrade_preflight(op.get_bind())
    op.drop_index("ix_decision_job_items_tenant_job", table_name="decision_job_items")
    op.drop_table("decision_job_items")
