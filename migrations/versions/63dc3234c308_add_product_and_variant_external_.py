"""add product and variant external identities

Revision ID: 63dc3234c308
Revises: 31b4a7d9c2e8
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "63dc3234c308"
down_revision: str | Sequence[str] | None = "31b4a7d9c2e8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _create_identity_table(
    table: str, entity_column: str, parent: str, entity_label: str
) -> None:
    op.create_table(
        table,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(entity_column, sa.Uuid(), nullable=False),
        sa.Column("source_system", sa.String(100), nullable=False),
        sa.Column("source_id", sa.String(255), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "length(trim(source_system)) > 0 "
            "AND source_system = trim(source_system) "
            "AND source_system = lower(source_system)",
            name=f"ck_{table}_source_system_canonical",
        ),
        sa.CheckConstraint(
            "length(trim(source_id)) > 0",
            name=f"ck_{table}_source_id_not_empty",
        ),
        sa.ForeignKeyConstraint([entity_column], [f"{parent}.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "source_system",
            entity_column,
            name=f"uq_{table}_{entity_label}",
        ),
        sa.UniqueConstraint("source_system", "source_id", name=f"uq_{table}_source"),
    )
    op.create_index(f"ix_{table}_{entity_column}", table, [entity_column], unique=False)


def upgrade() -> None:
    _create_identity_table(
        "product_external_identities", "product_id", "products", "product"
    )
    _create_identity_table(
        "product_variant_external_identities",
        "variant_id",
        "product_variants",
        "variant",
    )


def downgrade() -> None:
    op.drop_index(
        "ix_product_variant_external_identities_variant_id",
        table_name="product_variant_external_identities",
    )
    op.drop_table("product_variant_external_identities")
    op.drop_index(
        "ix_product_external_identities_product_id",
        table_name="product_external_identities",
    )
    op.drop_table("product_external_identities")
