"""add product snapshot revision metadata

Revision ID: 3e347a56e5ba
Revises: c706c928deaf
Create Date: 2026-11-16 18:09:32.639918

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = '3e347a56e5ba'
down_revision: str | Sequence[str] | None = 'c706c928deaf'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    with op.batch_alter_table("product_external_identities") as batch_op:
        batch_op.add_column(
            sa.Column(
                "source_revision",
                sa.Integer(),
                server_default=sa.text("0"),
                nullable=False,
            )
        )
        batch_op.add_column(
            sa.Column("snapshot_sha256", sa.String(length=64), nullable=True)
        )
        batch_op.add_column(
            sa.Column(
                "source_updated_at",
                sa.DateTime(timezone=True),
                nullable=True,
            )
        )
        batch_op.create_check_constraint(
            "ck_product_external_identities_revision_nonnegative",
            "source_revision >= 0",
        )
        batch_op.create_check_constraint(
            "ck_product_external_identities_hash_length",
            "snapshot_sha256 IS NULL OR length(snapshot_sha256) = 64",
        )


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table("product_external_identities") as batch_op:
        batch_op.drop_constraint(
            "ck_product_external_identities_hash_length",
            type_="check",
        )
        batch_op.drop_constraint(
            "ck_product_external_identities_revision_nonnegative",
            type_="check",
        )
        batch_op.drop_column("source_updated_at")
        batch_op.drop_column("snapshot_sha256")
        batch_op.drop_column("source_revision")
