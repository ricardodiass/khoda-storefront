from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.modules.integration_auth.models import IntegrationClient


class IntegrationSequenceCursor(Base):
    """Persistent sequence cursor for one external entity."""

    __tablename__ = "integration_sequence_cursors"

    __table_args__ = (
        UniqueConstraint(
            "integration_client_id",
            "entity_type",
            "source_id",
            name="uq_integration_sequence_cursors_source",
        ),
        CheckConstraint(
            "entity_type IN ('brand', 'category', 'product')",
            name="ck_integration_sequence_cursors_entity_type",
        ),
        CheckConstraint(
            "length(trim(source_id)) > 0",
            name="ck_integration_sequence_cursors_source_id",
        ),
        CheckConstraint(
            "last_received_sequence >= 0",
            name="ck_integration_sequence_cursors_received_nonnegative",
        ),
        CheckConstraint(
            "last_completed_sequence >= 0 "
            "AND last_completed_sequence <= last_received_sequence",
            name="ck_integration_sequence_cursors_completed_valid",
        ),
        Index(
            "ix_integration_sequence_cursors_client_entity",
            "integration_client_id",
            "entity_type",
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
    entity_type: Mapped[str] = mapped_column(String(16), nullable=False)
    source_id: Mapped[str] = mapped_column(String(255), nullable=False)
    last_received_sequence: Mapped[int] = mapped_column(
        BigInteger, default=0, server_default=text("0"), nullable=False
    )
    last_completed_sequence: Mapped[int] = mapped_column(
        BigInteger, default=0, server_default=text("0"), nullable=False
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

    integration_client: Mapped[IntegrationClient] = relationship()


class IntegrationIdempotencyRecord(Base):
    """Request fingerprint and replayable response for one logical client key."""

    __tablename__ = "integration_idempotency_records"

    __table_args__ = (
        UniqueConstraint(
            "integration_client_id",
            "idempotency_key",
            name="uq_integration_idempotency_records_client_key",
        ),
        CheckConstraint(
            "length(idempotency_key) > 0",
            name="ck_integration_idempotency_records_key_not_empty",
        ),
        CheckConstraint(
            "length(fingerprint) = 32",
            name="ck_integration_idempotency_records_fingerprint_length",
        ),
        CheckConstraint(
            "state IN ('processing', 'pending', 'completed')",
            name="ck_integration_idempotency_records_state",
        ),
        CheckConstraint(
            "length(request_method) > 0 AND length(request_path) > 0",
            name="ck_integration_idempotency_records_request_not_empty",
        ),
        Index(
            "ix_integration_idempotency_records_client_created",
            "integration_client_id",
            "created_at",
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
    idempotency_key: Mapped[str] = mapped_column(Text, nullable=False)
    fingerprint: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    request_method: Mapped[str] = mapped_column(String(10), nullable=False)
    request_path: Mapped[str] = mapped_column(Text, nullable=False)
    state: Mapped[str] = mapped_column(
        String(16), default="processing", server_default=text("'processing'"),
        nullable=False,
    )
    response_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    response_body: Mapped[dict | list | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    integration_client: Mapped[IntegrationClient] = relationship()


class IntegrationOperation(Base):
    """Durable asynchronous operation; technical failures leave it pending."""

    __tablename__ = "integration_operations"

    __table_args__ = (
        UniqueConstraint(
            "idempotency_record_id",
            name="uq_integration_operations_idempotency_record",
        ),
        UniqueConstraint(
            "sequence_cursor_id",
            "sequence_number",
            name="uq_integration_operations_cursor_sequence",
        ),
        CheckConstraint(
            "sequence_number > 0",
            name="ck_integration_operations_sequence_positive",
        ),
        CheckConstraint(
            "state IN ('pending', 'completed', 'blocked', 'awaiting_compliance')",
            name="ck_integration_operations_state",
        ),
        CheckConstraint(
            "(state = 'pending' AND completed_at IS NULL) OR "
            "(state <> 'pending' AND completed_at IS NOT NULL)",
            name="ck_integration_operations_completion_state",
        ),
        Index(
            "uq_integration_operations_one_pending_per_cursor",
            "sequence_cursor_id",
            unique=True,
            postgresql_where=text("state = 'pending'"),
            sqlite_where=text("state = 'pending'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    sequence_cursor_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("integration_sequence_cursors.id", ondelete="RESTRICT"),
        nullable=False,
    )
    idempotency_record_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("integration_idempotency_records.id", ondelete="RESTRICT"),
        nullable=False,
    )
    sequence_number: Mapped[int] = mapped_column(BigInteger, nullable=False)
    state: Mapped[str] = mapped_column(
        String(32), default="pending", server_default=text("'pending'"),
        nullable=False,
    )
    outcome_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    sequence_cursor: Mapped[IntegrationSequenceCursor] = relationship()
    idempotency_record: Mapped[IntegrationIdempotencyRecord] = relationship()
