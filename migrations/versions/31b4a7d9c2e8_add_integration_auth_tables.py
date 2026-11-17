"""add integration authentication tables

Revision ID: 31b4a7d9c2e8
Revises: 9c3f7a1d2b60
Create Date: 2026-11-11

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "31b4a7d9c2e8"
down_revision: str | Sequence[str] | None = "9c3f7a1d2b60"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "integration_clients",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=100), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column(
            "is_active",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "length(trim(code)) > 0 AND code = trim(code) AND code = lower(code)",
            name="ck_integration_clients_code_canonical",
        ),
        sa.CheckConstraint(
            "length(trim(name)) > 0",
            name="ck_integration_clients_name_not_empty",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code", name="uq_integration_clients_code"),
    )

    op.create_table(
        "integration_credentials",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("integration_client_id", sa.Uuid(), nullable=False),
        sa.Column("key_id", sa.String(length=64), nullable=False),
        sa.Column("secret_hash", sa.LargeBinary(), nullable=False),
        sa.Column("pepper_version", sa.String(length=32), nullable=False),
        sa.Column("label", sa.String(length=100), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revocation_reason", sa.String(length=255), nullable=True),
        sa.CheckConstraint(
            "length(trim(key_id)) > 0",
            name="ck_integration_credentials_key_id_not_empty",
        ),
        sa.CheckConstraint(
            "length(trim(pepper_version)) > 0",
            name="ck_integration_credentials_pepper_version_not_empty",
        ),
        sa.CheckConstraint(
            "length(trim(label)) > 0",
            name="ck_integration_credentials_label_not_empty",
        ),
        sa.CheckConstraint(
            "length(secret_hash) = 32",
            name="ck_integration_credentials_secret_hash_length",
        ),
        sa.CheckConstraint(
            "expires_at > created_at",
            name="ck_integration_credentials_expiration_after_creation",
        ),
        sa.CheckConstraint(
            "revoked_at IS NULL OR revoked_at >= created_at",
            name="ck_integration_credentials_revocation_after_creation",
        ),
        sa.ForeignKeyConstraint(
            ["integration_client_id"],
            ["integration_clients.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("key_id", name="uq_integration_credentials_key_id"),
    )
    op.create_index(
        "ix_integration_credentials_integration_client_id",
        "integration_credentials",
        ["integration_client_id"],
        unique=False,
    )

    op.create_table(
        "integration_credential_scopes",
        sa.Column("credential_id", sa.Uuid(), nullable=False),
        sa.Column("scope", sa.String(length=100), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "length(trim(scope)) > 0 AND scope = trim(scope) AND scope = lower(scope)",
            name="ck_integration_credential_scopes_scope_canonical",
        ),
        sa.ForeignKeyConstraint(
            ["credential_id"],
            ["integration_credentials.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("credential_id", "scope"),
    )


def downgrade() -> None:
    op.drop_table("integration_credential_scopes")
    op.drop_index(
        "ix_integration_credentials_integration_client_id",
        table_name="integration_credentials",
    )
    op.drop_table("integration_credentials")
    op.drop_table("integration_clients")
