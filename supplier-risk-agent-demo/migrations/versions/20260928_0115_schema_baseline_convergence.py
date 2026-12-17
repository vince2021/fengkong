"""Converge the migrated schema with the production ORM baseline.

Revision ID: 20260928_0115
Revises: 20260927_0114
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260928_0115"
down_revision = "20260927_0114"
branch_labels = None
depends_on = None


ADDED_INDEXES = (
    ("model_risk_review_assignments", "created_at"),
    ("model_risk_review_delegations", "created_at"),
    ("model_risk_review_saved_views", "created_at"),
    ("model_validation_report_issuances", "model_change_id"),
    ("supervised_validation_attachments", "model_change_id"),
    ("supervised_validation_attachments", "scan_status"),
    ("supervised_validation_attachments", "status"),
)


def upgrade() -> None:
    # Missing evidence stays empty and cannot become supervised evidence.
    op.execute(sa.text(
        "UPDATE model_changes SET supervised_validation_evidence_json = '{}' "
        "WHERE supervised_validation_evidence_json IS NULL"
    ))
    with op.batch_alter_table("model_changes") as batch:
        batch.alter_column("supervised_validation_evidence_json", existing_type=sa.JSON(),
                           existing_nullable=True, nullable=False)
    with op.batch_alter_table("model_validation_report_issuances") as batch:
        batch.alter_column("signature", existing_type=sa.String(64), type_=sa.Text(),
                           existing_nullable=False)
    for table, column in ADDED_INDEXES:
        op.create_index(f"ix_{table}_{column}", table, [column])


def downgrade_preflight(connection) -> None:
    too_long = connection.execute(sa.text(
        "SELECT id FROM model_validation_report_issuances WHERE length(signature) > 64 LIMIT 1"
    )).first()
    if too_long:
        raise RuntimeError(
            "Cannot downgrade: signatures longer than 64 characters cannot be represented "
            "by the previous schema; restore a verified backup instead of truncating evidence"
        )


def downgrade() -> None:
    # Also guard direct invocation outside the migration environment.
    downgrade_preflight(op.get_bind())
    for table, column in reversed(ADDED_INDEXES):
        op.drop_index(f"ix_{table}_{column}", table_name=table)
    with op.batch_alter_table("model_validation_report_issuances") as batch:
        batch.alter_column("signature", existing_type=sa.Text(), type_=sa.String(64),
                           existing_nullable=False)
    with op.batch_alter_table("model_changes") as batch:
        batch.alter_column("supervised_validation_evidence_json", existing_type=sa.JSON(),
                           existing_nullable=False, nullable=True)
