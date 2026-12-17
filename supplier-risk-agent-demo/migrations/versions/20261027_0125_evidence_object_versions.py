"""Bind new credit reports and validation attachments to actual S3 versions."""
from alembic import op
import sqlalchemy as sa

revision = "20261027_0125"
down_revision = "20261027_0124"
branch_labels = None
depends_on = None

TABLES = ("credit_reports", "supervised_validation_attachments")


def upgrade() -> None:
    for table in TABLES:
        op.add_column(table, sa.Column("object_version_id", sa.String(1024), nullable=True))


def downgrade_preflight(connection) -> None:
    for table in TABLES:
        if connection.execute(sa.text(f"SELECT id FROM {table} WHERE object_version_id IS NOT NULL LIMIT 1")).first():
            raise RuntimeError("Cannot downgrade while evidence object version bindings exist")


def downgrade() -> None:
    downgrade_preflight(op.get_bind())
    for table in reversed(TABLES):
        op.drop_column(table, "object_version_id")
