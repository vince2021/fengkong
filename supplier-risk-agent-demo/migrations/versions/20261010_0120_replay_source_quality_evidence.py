"""Bind replay snapshots to verified source-quality evidence.

Revision ID: 20261010_0120
Revises: 20261008_0119
"""
from __future__ import annotations

import json

from alembic import op
import sqlalchemy as sa


revision = "20261010_0120"
down_revision = "20261008_0119"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("rule_center_replay_dataset_snapshots") as batch:
        batch.add_column(sa.Column("source_evidence_json", sa.JSON(), nullable=True))
    op.execute(sa.text(
        "UPDATE rule_center_replay_dataset_snapshots "
        "SET source_evidence_json = '{}' WHERE source_evidence_json IS NULL"
    ))
    with op.batch_alter_table("rule_center_replay_dataset_snapshots") as batch:
        batch.alter_column(
            "source_evidence_json", existing_type=sa.JSON(), existing_nullable=True, nullable=False
        )


def downgrade() -> None:
    rows = op.get_bind().execute(sa.text(
        "SELECT source_evidence_json FROM rule_center_replay_dataset_snapshots "
        "WHERE source_evidence_json IS NOT NULL"
    ))
    for row in rows:
        value = row[0]
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except json.JSONDecodeError:
                value = {"unparseable": True}
        if value:
            raise RuntimeError("Cannot downgrade while replay source-quality evidence exists")
    with op.batch_alter_table("rule_center_replay_dataset_snapshots") as batch:
        batch.drop_column("source_evidence_json")
