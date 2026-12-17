"""Add execution fencing without inventing owners for historical jobs."""
from alembic import op
import sqlalchemy as sa

revision = "20261110_0127"
down_revision = "20261110_0126"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("decision_jobs", sa.Column("execution_generation", sa.Integer, nullable=False, server_default="0"))
    op.add_column("decision_jobs", sa.Column("execution_token", sa.String(36), nullable=True))
    op.add_column("decision_jobs", sa.Column("execution_owner", sa.String(128), nullable=True))
    op.add_column("decision_jobs", sa.Column("execution_lease_expires_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("decision_job_items", sa.Column("execution_generation", sa.Integer, nullable=False, server_default="0"))


def downgrade_preflight(connection):
    if connection.execute(sa.text("SELECT id FROM decision_jobs WHERE execution_generation != 0 OR execution_token IS NOT NULL OR execution_owner IS NOT NULL OR execution_lease_expires_at IS NOT NULL LIMIT 1")).first():
        raise RuntimeError("Cannot downgrade while batch execution ownership evidence exists")
    if connection.execute(sa.text("SELECT job_id FROM decision_job_items WHERE execution_generation != 0 LIMIT 1")).first():
        raise RuntimeError("Cannot downgrade while batch execution ownership evidence exists")


def downgrade():
    downgrade_preflight(op.get_bind())
    op.drop_column("decision_job_items", "execution_generation")
    for column in ("execution_lease_expires_at", "execution_owner", "execution_token", "execution_generation"):
        op.drop_column("decision_jobs", column)
