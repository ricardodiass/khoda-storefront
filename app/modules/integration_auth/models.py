from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    LargeBinary,
    String,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class IntegrationClient(Base):
    __tablename__ = "integration_clients"

    __table_args__ = (
        UniqueConstraint("code", name="uq_integration_clients_code"),
        CheckConstraint(
            "length(trim(code)) > 0 AND code = trim(code) AND code = lower(code)",
            name="ck_integration_clients_code_canonical",
        ),
        CheckConstraint(
            "length(trim(name)) > 0",
            name="ck_integration_clients_name_not_empty",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    code: Mapped[str] = mapped_column(String(100), nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=text("true"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    credentials: Mapped[list[IntegrationCredential]] = relationship(
        back_populates="integration_client",
        passive_deletes="all",
    )


class IntegrationCredential(Base):
    __tablename__ = "integration_credentials"

    __table_args__ = (
        UniqueConstraint("key_id", name="uq_integration_credentials_key_id"),
        CheckConstraint(
            "length(trim(key_id)) > 0",
            name="ck_integration_credentials_key_id_not_empty",
        ),
        CheckConstraint(
            "length(trim(pepper_version)) > 0",
            name="ck_integration_credentials_pepper_version_not_empty",
        ),
        CheckConstraint(
            "length(trim(label)) > 0",
            name="ck_integration_credentials_label_not_empty",
        ),
        CheckConstraint(
            "length(secret_hash) = 32",
            name="ck_integration_credentials_secret_hash_length",
        ),
        CheckConstraint(
            "expires_at > created_at",
            name="ck_integration_credentials_expiration_after_creation",
        ),
        CheckConstraint(
            "revoked_at IS NULL OR revoked_at >= created_at",
            name="ck_integration_credentials_revocation_after_creation",
        ),
        Index(
            "ix_integration_credentials_integration_client_id",
            "integration_client_id",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    integration_client_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("integration_clients.id", ondelete="RESTRICT"),
        nullable=False,
    )
    key_id: Mapped[str] = mapped_column(String(64), nullable=False)
    secret_hash: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    pepper_version: Mapped[str] = mapped_column(String(32), nullable=False)
    label: Mapped[str] = mapped_column(String(100), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    revocation_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)

    integration_client: Mapped[IntegrationClient] = relationship(
        back_populates="credentials"
    )
    scopes: Mapped[list[IntegrationCredentialScope]] = relationship(
        back_populates="credential",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class IntegrationCredentialScope(Base):
    __tablename__ = "integration_credential_scopes"

    __table_args__ = (
        CheckConstraint(
            "length(trim(scope)) > 0 AND scope = trim(scope) AND scope = lower(scope)",
            name="ck_integration_credential_scopes_scope_canonical",
        ),
    )

    credential_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("integration_credentials.id", ondelete="CASCADE"),
        primary_key=True,
    )
    scope: Mapped[str] = mapped_column(String(100), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    credential: Mapped[IntegrationCredential] = relationship(back_populates="scopes")
