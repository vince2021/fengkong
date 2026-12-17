"""Add durable ownership leases to the notification outbox.

Revision ID: 20260928_0116
Revises: 20260928_0115
"""
from alembic import op
import sqlalchemy as sa


revision = "20260928_0116"
down_revision = "20260928_0115"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for name, type_ in (
        ("lease_token", sa.String(36)), ("lease_owner", sa.String(128)),
        ("lease_acquired_at", sa.DateTime(timezone=True)), ("lease_expires_at", sa.DateTime(timezone=True)),
    ):
        op.add_column("tenant_notification_deliveries", sa.Column(name, type_, nullable=True))
    op.create_index("ix_tenant_notification_delivery_lease_due", "tenant_notification_deliveries",
                    ["tenant_id", "status", "lease_expires_at"])


def downgrade_preflight(connection) -> None:
    in_flight = connection.execute(sa.text(
        "SELECT id FROM tenant_notification_deliveries WHERE lease_token IS NOT NULL LIMIT 1"
    )).first()
    if in_flight:
        raise RuntimeError("Cannot downgrade notification leases while claims remain; stop workers and reconcile deliveries first")


def downgrade() -> None:
    downgrade_preflight(op.get_bind())
    op.drop_index("ix_tenant_notification_delivery_lease_due", table_name="tenant_notification_deliveries")
    with op.batch_alter_table("tenant_notification_deliveries") as batch:
        for name in ("lease_expires_at", "lease_acquired_at", "lease_owner", "lease_token"):
            batch.drop_column(name)
