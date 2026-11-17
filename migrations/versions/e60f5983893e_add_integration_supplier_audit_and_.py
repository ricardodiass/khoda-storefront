"""add integration supplier audit and review snapshot

Revision ID: e60f5983893e
Revises: 3e347a56e5ba
Create Date: 2026-11-16 18:23:53.426615

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e60f5983893e"
down_revision: str | Sequence[str] | None = "3e347a56e5ba"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    with op.batch_alter_table("product_suppliers") as batch_op:
        batch_op.alter_column(
            "created_by_user_id",
            existing_type=sa.Uuid(),
            nullable=True,
        )
        batch_op.add_column(
            sa.Column("created_by_integration_client_id", sa.Uuid(), nullable=True)
        )
        batch_op.create_foreign_key(
            "fk_product_suppliers_created_by_integration_client_id",
            "integration_clients",
            ["created_by_integration_client_id"],
            ["id"],
            ondelete="RESTRICT",
        )
        batch_op.create_check_constraint(
            "ck_product_suppliers_exactly_one_creator",
            "("
            "created_by_user_id IS NOT NULL "
            "AND created_by_integration_client_id IS NULL"
            ") OR ("
            "created_by_user_id IS NULL "
            "AND created_by_integration_client_id IS NOT NULL"
            ")",
        )

    with op.batch_alter_table("compliance_reviews") as batch_op:
        batch_op.add_column(
            sa.Column("product_snapshot_sha256", sa.String(length=64), nullable=True)
        )
        batch_op.create_check_constraint(
            "ck_compliance_reviews_snapshot_hash_length",
            "product_snapshot_sha256 IS NULL "
            "OR length(product_snapshot_sha256) = 64",
        )


def downgrade() -> None:
    """Downgrade schema."""
    bind = op.get_bind()
    m2m_links = bind.execute(
        sa.text(
            "SELECT count(*) FROM product_suppliers "
            "WHERE created_by_user_id IS NULL"
        )
    ).scalar_one()

    if m2m_links:
        raise RuntimeError(
            "Não é possível reverter: existem vínculos criados por clientes M2M."
        )

    with op.batch_alter_table("compliance_reviews") as batch_op:
        batch_op.drop_constraint(
            "ck_compliance_reviews_snapshot_hash_length",
            type_="check",
        )
        batch_op.drop_column("product_snapshot_sha256")

    with op.batch_alter_table("product_suppliers") as batch_op:
        batch_op.drop_constraint(
            "ck_product_suppliers_exactly_one_creator",
            type_="check",
        )
        batch_op.drop_constraint(
            "fk_product_suppliers_created_by_integration_client_id",
            type_="foreignkey",
        )
        batch_op.drop_column("created_by_integration_client_id")
        batch_op.alter_column(
            "created_by_user_id",
            existing_type=sa.Uuid(),
            nullable=False,
        )
