"""add product variant fulfillment mode

Revision ID: c706c928deaf
Revises: 06b175ba4235
Create Date: 2026-11-16 18:06:02.284749

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'c706c928deaf'
down_revision: str | Sequence[str] | None = '06b175ba4235'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    with op.batch_alter_table("product_variants") as batch_op:
        batch_op.add_column(
            sa.Column(
                "fulfillment_mode",
                sa.String(length=24),
                server_default=sa.text("'OWN_STOCK'"),
                nullable=False,
            )
        )
        batch_op.create_check_constraint(
            "ck_product_variants_fulfillment_mode",
            "fulfillment_mode IN ('OWN_STOCK', 'SUPPLIER_DIRECT')",
        )


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table("product_variants") as batch_op:
        batch_op.drop_constraint(
            "ck_product_variants_fulfillment_mode",
            type_="check",
        )
        batch_op.drop_column("fulfillment_mode")
