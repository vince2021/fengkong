"""Persist counterparty import data-quality evidence.

Revision ID: 20261008_0119
Revises: 20261001_0118
"""
from __future__ import annotations

import json

from alembic import op
import sqlalchemy as sa


revision = "20261008_0119"
down_revision = "20261001_0118"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("counterparty_import_batches") as batch:
        batch.add_column(sa.Column("quality_report_json", sa.JSON(), nullable=True))
    op.execute(sa.text("UPDATE counterparty_import_batches SET quality_report_json = '{}' WHERE quality_report_json IS NULL"))
    with op.batch_alter_table("counterparty_import_batches") as batch:
        batch.alter_column("quality_report_json", existing_type=sa.JSON(), existing_nullable=True, nullable=False)


def downgrade() -> None:
    row = op.get_bind().execute(sa.text(
        "SELECT quality_report_json FROM counterparty_import_batches "
        "WHERE quality_report_json IS NOT NULL LIMIT 1"
    )).first()
    if row:
        value = row[0]
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except json.JSONDecodeError:
                value = {"unparseable": True}
        if value:
            raise RuntimeError("Cannot downgrade while counterparty import quality evidence exists")
    with op.batch_alter_table("counterparty_import_batches") as batch:
        batch.drop_column("quality_report_json")
