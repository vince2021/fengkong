"""Freeze new indicator evidence definitions without inventing old provenance.

Revision ID: 20261011_0123
Revises: 20261010_0122
"""
from alembic import op
import sqlalchemy as sa

revision = "20261011_0123"
down_revision = "20261010_0122"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("enterprise_indicator_observations", sa.Column("definition_snapshot_json", sa.JSON(), nullable=True))
    op.add_column("enterprise_indicator_observations", sa.Column("definition_snapshot_hash", sa.String(64), nullable=True))


def downgrade_preflight(connection) -> None:
    if connection.execute(sa.text("SELECT id FROM enterprise_indicator_observations WHERE definition_snapshot_hash IS NOT NULL OR definition_snapshot_json IS NOT NULL LIMIT 1")).first():
        raise RuntimeError("Cannot downgrade while indicator observation definition evidence exists")


def downgrade() -> None:
    downgrade_preflight(op.get_bind())
    op.drop_column("enterprise_indicator_observations", "definition_snapshot_hash")
    op.drop_column("enterprise_indicator_observations", "definition_snapshot_json")
