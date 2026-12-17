"""Version outbound notification secrets and invalidate preflight on rotation.

Revision ID: 20261001_0117
Revises: 20260928_0116
"""
from alembic import op
import sqlalchemy as sa


revision = "20261001_0117"
down_revision = "20260928_0116"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tenant_notification_channels", sa.Column("secret_generation", sa.Integer(), nullable=True))
    op.execute(sa.text("UPDATE tenant_notification_channels SET secret_generation = 1 WHERE secret_generation IS NULL"))
    with op.batch_alter_table("tenant_notification_channels") as batch:
        batch.alter_column("secret_generation", existing_type=sa.Integer(), existing_nullable=True, nullable=False)
    op.add_column("tenant_notification_deliveries", sa.Column("secret_generation", sa.Integer(), nullable=True))
    op.execute(sa.text(
        "UPDATE tenant_notification_deliveries SET secret_generation = "
        "COALESCE((SELECT secret_generation FROM tenant_notification_channels "
        "WHERE tenant_notification_channels.tenant_id = tenant_notification_deliveries.tenant_id "
        "AND tenant_notification_channels.id = tenant_notification_deliveries.channel_id), 1) "
        "WHERE secret_generation IS NULL"
    ))
    with op.batch_alter_table("tenant_notification_deliveries") as batch:
        batch.alter_column("secret_generation", existing_type=sa.Integer(), existing_nullable=True, nullable=False)


def downgrade_preflight(connection) -> None:
    invalid = connection.execute(sa.text(
        "SELECT id FROM tenant_notification_channels WHERE secret_generation IS NULL OR secret_generation < 1 "
        "UNION ALL SELECT id FROM tenant_notification_deliveries WHERE secret_generation IS NULL OR secret_generation < 1 LIMIT 1"
    )).first()
    if invalid:
        raise RuntimeError("Cannot downgrade notification secret generations with invalid evidence")


def downgrade() -> None:
    downgrade_preflight(op.get_bind())
    with op.batch_alter_table("tenant_notification_deliveries") as batch:
        batch.drop_column("secret_generation")
    with op.batch_alter_table("tenant_notification_channels") as batch:
        batch.drop_column("secret_generation")
