"""Stable spool identities and atomic automatic-usage receipts."""

from uuid import uuid4

import sqlalchemy as sa
from alembic import op

revision = "d2a71c4e90b3"
down_revision = "c8e41a2b9f70"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Preserve inventory while adding restart-safe usage accounting."""
    op.add_column("spool", sa.Column("usage_uuid", sa.String(36), nullable=True))
    connection = op.get_bind()
    for row in connection.execute(sa.text("SELECT id FROM spool")):
        connection.execute(
            sa.text("UPDATE spool SET usage_uuid = :identity WHERE id = :id"),
            {"identity": str(uuid4()), "id": row[0]},
        )
    with op.batch_alter_table("spool") as batch:
        batch.alter_column("usage_uuid", existing_type=sa.String(36), nullable=False)
        batch.create_unique_constraint("uq_spool_usage_uuid", ["usage_uuid"])
    op.create_table(
        "usage_receipt",
        sa.Column("event_id", sa.String(36), primary_key=True),
        sa.Column("installation_id", sa.String(36), nullable=False),
        sa.Column("binding_id", sa.String(36), nullable=False),
        sa.Column("spool_id", sa.Integer(), nullable=False),
        sa.Column("spool_uuid", sa.String(36), nullable=False),
        sa.Column("length_um", sa.BigInteger(), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("error", sa.String(256), nullable=True),
        sa.Column("received_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_usage_receipt_installation_id", "usage_receipt", ["installation_id"])
    op.create_index("ix_usage_receipt_binding_id", "usage_receipt", ["binding_id"])


def downgrade() -> None:
    """Require a reviewed backup rather than discarding consumption receipts."""
    raise RuntimeError("Restore a reviewed backup rather than deleting automatic usage receipts.")
