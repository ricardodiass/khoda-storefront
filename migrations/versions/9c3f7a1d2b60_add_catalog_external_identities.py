"""add external identities for brands and categories

Revision ID: 9c3f7a1d2b60
Revises: 44e714c595c9
Create Date: 2026-11-11

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "9c3f7a1d2b60"
down_revision: str | Sequence[str] | None = "44e714c595c9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "brand_external_identities",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("source_system", sa.String(length=100), nullable=False),
        sa.Column("source_id", sa.String(length=255), nullable=False),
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
            name="ck_brand_external_identities_source_system_canonical",
        ),
        sa.CheckConstraint(
            "length(trim(source_id)) > 0",
            name="ck_brand_external_identities_source_id_not_empty",
        ),
        sa.ForeignKeyConstraint(["brand_id"], ["brands.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "source_system", "brand_id", name="uq_brand_external_identities_brand"
        ),
        sa.UniqueConstraint(
            "source_system", "source_id", name="uq_brand_external_identities_source"
        ),
    )
    op.create_index(
        "ix_brand_external_identities_brand_id",
        "brand_external_identities",
        ["brand_id"],
        unique=False,
    )

    op.create_table(
        "category_external_identities",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("category_id", sa.Uuid(), nullable=False),
        sa.Column("source_system", sa.String(length=100), nullable=False),
        sa.Column("source_id", sa.String(length=255), nullable=False),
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
            name="ck_category_external_identities_source_system_canonical",
        ),
        sa.CheckConstraint(
            "length(trim(source_id)) > 0",
            name="ck_category_external_identities_source_id_not_empty",
        ),
        sa.ForeignKeyConstraint(
            ["category_id"], ["categories.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "source_system",
            "category_id",
            name="uq_category_external_identities_category",
        ),
        sa.UniqueConstraint(
            "source_system",
            "source_id",
            name="uq_category_external_identities_source",
        ),
    )
    op.create_index(
        "ix_category_external_identities_category_id",
        "category_external_identities",
        ["category_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_category_external_identities_category_id",
        table_name="category_external_identities",
    )
    op.drop_table("category_external_identities")
    op.drop_index(
        "ix_brand_external_identities_brand_id",
        table_name="brand_external_identities",
    )
    op.drop_table("brand_external_identities")
