"""Add tenant-governed online decision input quality policy.

Revision ID: 20261010_0121
Revises: 20261010_0120
"""
from __future__ import annotations

from hashlib import sha256
import json

from alembic import op
import sqlalchemy as sa


revision = "20261010_0121"
down_revision = "20261010_0120"
branch_labels = None
depends_on = None

DEFAULT_POLICY = {
    "schema_version": "decision-input-quality-policy-v1",
    "default_mode": "observe",
    "scenario_modes": {},
}
DEFAULT_POLICY_HASH = sha256(
    json.dumps(DEFAULT_POLICY, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
).hexdigest()


def upgrade() -> None:
    with op.batch_alter_table("tenants") as batch:
        batch.add_column(sa.Column("decision_input_policy_json", sa.JSON(), nullable=True))
        batch.add_column(sa.Column("decision_input_policy_hash", sa.String(length=64), nullable=True))
        batch.add_column(sa.Column("decision_input_policy_version", sa.Integer(), nullable=True))
    bind = op.get_bind()
    tenants = sa.table("tenants",
        sa.column("decision_input_policy_json", sa.JSON()),
        sa.column("decision_input_policy_hash", sa.String(length=64)),
        sa.column("decision_input_policy_version", sa.Integer()),
    )
    bind.execute(tenants.update().values(
        decision_input_policy_json=DEFAULT_POLICY,
        decision_input_policy_hash=DEFAULT_POLICY_HASH,
        decision_input_policy_version=1,
    ))
    with op.batch_alter_table("tenants") as batch:
        batch.alter_column("decision_input_policy_json", existing_type=sa.JSON(), nullable=False)
        batch.alter_column("decision_input_policy_hash", existing_type=sa.String(length=64), nullable=False)
        batch.alter_column("decision_input_policy_version", existing_type=sa.Integer(), nullable=False)


def downgrade_preflight(connection) -> None:
    count = connection.execute(sa.text(
        "SELECT COUNT(*) FROM tenants WHERE decision_input_policy_version > 1 "
        "OR decision_input_policy_hash != :default_hash"
    ), {"default_hash": DEFAULT_POLICY_HASH}).scalar()
    if count:
        raise RuntimeError("Cannot downgrade while governed decision input quality policies exist")


def downgrade() -> None:
    downgrade_preflight(op.get_bind())
    with op.batch_alter_table("tenants") as batch:
        batch.drop_column("decision_input_policy_version")
        batch.drop_column("decision_input_policy_hash")
        batch.drop_column("decision_input_policy_json")
