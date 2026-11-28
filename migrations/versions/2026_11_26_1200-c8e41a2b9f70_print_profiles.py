"""Add informational printers and saved Orca filament profiles.

Revision ID: c8e41a2b9f70
Revises: fe4970567bb3
Create Date: 2026-11-26 12:00:00
"""

import sqlalchemy as sa
from alembic import op

revision = "c8e41a2b9f70"
down_revision = "fe4970567bb3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add profile storage without changing existing inventory data."""
    op.create_table(
        "printer",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("nozzle_diameters", sa.Text(), nullable=False),
        sa.Column("comment", sa.String(1024), nullable=True),
    )
    op.create_table(
        "print_profile",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("filament_id", sa.Integer(), sa.ForeignKey("filament.id", ondelete="CASCADE"), nullable=True),
        sa.Column("spool_id", sa.Integer(), sa.ForeignKey("spool.id", ondelete="CASCADE"), nullable=True),
        sa.Column("printer_id", sa.Integer(), sa.ForeignKey("printer.id", ondelete="SET NULL"), nullable=True),
        sa.Column("nozzle_diameter", sa.Float(), nullable=True),
        sa.Column("notes", sa.String(4096), nullable=True),
        sa.Column("config", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    for column in ("filament_id", "spool_id", "printer_id"):
        op.create_index(f"ix_print_profile_{column}", "print_profile", [column])


def downgrade() -> None:
    """Remove profile storage."""
    op.drop_table("print_profile")
    op.drop_table("printer")
