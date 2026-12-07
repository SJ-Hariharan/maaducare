"""add optional per-recording media slot idempotency reference

Revision ID: a1b2c3d4e5f6
Revises: 242f068826f6
Create Date: 2026-12-07
"""
from alembic import op
import sqlalchemy as sa


revision = "a1b2c3d4e5f6"
down_revision = "242f068826f6"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("media_assets") as batch_op:
        batch_op.add_column(sa.Column("client_file_ref", sa.String(length=64), nullable=True))
        batch_op.create_unique_constraint(
            "uq_media_recording_client_file_ref", ["recording_id", "client_file_ref"])


def downgrade():
    with op.batch_alter_table("media_assets") as batch_op:
        batch_op.drop_constraint("uq_media_recording_client_file_ref", type_="unique")
        batch_op.drop_column("client_file_ref")
