"""Pin new ordinary documents to the S3 version returned by their upload.

Revision ID: 20261027_0124
Revises: 20261011_0123
"""
from alembic import op
import sqlalchemy as sa

revision = "20261027_0124"
down_revision = "20261011_0123"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # No backfill: a historical object's original VersionId cannot be inferred.
    op.add_column("documents", sa.Column("object_version_id", sa.String(1024), nullable=True))


def downgrade_preflight(connection) -> None:
    if connection.execute(sa.text("SELECT id FROM documents WHERE object_version_id IS NOT NULL LIMIT 1")).first():
        raise RuntimeError("Cannot downgrade while document object version bindings exist")


def downgrade() -> None:
    downgrade_preflight(op.get_bind())
    op.drop_column("documents", "object_version_id")
