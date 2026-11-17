from __future__ import annotations

import hashlib
import hmac
import json
import re
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.modules.integration_auth.models import IntegrationClient
from app.modules.integration_auth.operations import (
    IntegrationIdempotencyRecord,
    IntegrationOperation,
    IntegrationSequenceCursor,
)

_ENTITY_TYPES = frozenset({"brand", "category", "product"})
_TERMINAL_STATES = frozenset(
    {"completed", "blocked", "awaiting_compliance"}
)
_ALLOWED_METHODS = frozenset({"PUT", "POST", "DELETE"})
_KEY_PATTERN = re.compile(r"[!-~]{1,255}\Z")
_FINGERPRINT_VERSION = "khoda-idempotency-fingerprint-v1"


class OperationServiceError(ValueError):
    """Base exception for integration operation service errors."""


class InvalidIdempotencyKey(OperationServiceError):
    code = "idempotency_key_invalid"


class IdempotencyKeyReused(OperationServiceError):
    code = "idempotency_key_reused"


class IdempotencyRequestInProgress(OperationServiceError):
    code = "idempotency_request_in_progress"


class SequenceConflict(OperationServiceError):
    def __init__(
        self,
        code: str,
        next_expected_sequence: int,
        operation_id: uuid.UUID | None = None,
    ) -> None:
        super().__init__(code)
        self.code = code
        self.next_expected_sequence = next_expected_sequence
        self.operation_id = operation_id


@dataclass(frozen=True)
class IdempotencyClaim:
    record: IntegrationIdempotencyRecord
    replay: bool


def build_request_fingerprint(
    integration_client: IntegrationClient,
    *,
    method: str,
    path: str,
    payload: Mapping[str, Any],
) -> bytes:
    """Hash the canonical semantic request, excluding volatile credentials."""
    normalized_method = method.upper()

    if normalized_method not in _ALLOWED_METHODS:
        raise ValueError("Unsupported mutating HTTP method.")
    if not path.startswith("/") or "?" in path:
        raise ValueError("The request path must be absolute and contain no query.")
    if not isinstance(payload, Mapping):
        raise ValueError("The semantic payload must be a mapping.")

    canonical_request = {
        "version": _FINGERPRINT_VERSION,
        "integration_client_id": str(integration_client.id),
        "source_system": integration_client.code,
        "method": normalized_method,
        "path": path,
        "payload": payload,
    }

    try:
        serialized = json.dumps(
            canonical_request,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError) as error:
        raise ValueError("The semantic payload must contain JSON values.") from error

    return hashlib.sha256(serialized).digest()


def _validate_idempotency_key(key: str) -> None:
    if not isinstance(key, str) or _KEY_PATTERN.fullmatch(key) is None:
        raise InvalidIdempotencyKey(
            "Idempotency-Key must contain 1 to 255 visible ASCII characters."
        )


def _resolve_idempotency_replay(
    record: IntegrationIdempotencyRecord,
    fingerprint: bytes,
) -> IdempotencyClaim:
    if not hmac.compare_digest(record.fingerprint, fingerprint):
        raise IdempotencyKeyReused("The key was already used for another request.")

    if record.state == "processing":
        raise IdempotencyRequestInProgress(
            "A request with this key is already being processed."
        )

    if record.state not in {"pending", "completed"}:
        raise RuntimeError("Unknown persisted idempotency state.")

    return IdempotencyClaim(record=record, replay=True)


def claim_idempotency_record(
    session: Session,
    integration_client: IntegrationClient,
    *,
    key: str,
    method: str,
    path: str,
    payload: Mapping[str, Any],
) -> IdempotencyClaim:
    """Claim a key or return its original pending/terminal result.

    The caller must keep this operation in the same transaction as sequence
    validation, catalog changes and response persistence. On rejected commands,
    the caller must roll back the transaction.
    """
    _validate_idempotency_key(key)
    fingerprint = build_request_fingerprint(
        integration_client,
        method=method,
        path=path,
        payload=payload,
    )

    statement = (
        select(IntegrationIdempotencyRecord)
        .where(
            IntegrationIdempotencyRecord.integration_client_id
            == integration_client.id,
            IntegrationIdempotencyRecord.idempotency_key == key,
        )
        .with_for_update()
    )
    existing = session.scalar(statement)

    if existing is not None:
        return _resolve_idempotency_replay(existing, fingerprint)

    record = IntegrationIdempotencyRecord(
        integration_client_id=integration_client.id,
        idempotency_key=key,
        fingerprint=fingerprint,
        request_method=method.upper(),
        request_path=path,
        state="processing",
    )

    try:
        with session.begin_nested():
            session.add(record)
            session.flush()
    except IntegrityError:
        # Another transaction may have claimed the same key first.
        existing = session.scalar(statement)
        if existing is None:
            raise
        return _resolve_idempotency_replay(existing, fingerprint)

    return IdempotencyClaim(record=record, replay=False)


def complete_idempotency_record(
    record: IntegrationIdempotencyRecord,
    *,
    response_status: int,
    response_body: dict[str, Any] | list[Any],
) -> None:
    """Persist the terminal response for synchronous or completed commands."""
    if not 200 <= response_status <= 599:
        raise ValueError("Invalid HTTP response status.")

    record.state = "completed"
    record.response_status = response_status
    record.response_body = response_body


def _get_or_create_sequence_cursor(
    session: Session,
    integration_client: IntegrationClient,
    *,
    entity_type: str,
    source_id: str,
) -> IntegrationSequenceCursor:
    statement = (
        select(IntegrationSequenceCursor)
        .where(
            IntegrationSequenceCursor.integration_client_id
            == integration_client.id,
            IntegrationSequenceCursor.entity_type == entity_type,
            IntegrationSequenceCursor.source_id == source_id,
        )
        .with_for_update()
    )
    cursor = session.scalar(statement)

    if cursor is not None:
        return cursor

    candidate = IntegrationSequenceCursor(
        integration_client_id=integration_client.id,
        entity_type=entity_type,
        source_id=source_id,
    )

    try:
        with session.begin_nested():
            session.add(candidate)
            session.flush()
    except IntegrityError:
        # The unique constraint serializes creation of the first cursor.
        cursor = session.scalar(statement)
        if cursor is None:
            raise
        return cursor

    return candidate


def reserve_sequence(
    session: Session,
    integration_client: IntegrationClient,
    *,
    entity_type: str,
    source_id: str,
    sequence_number: int,
    asynchronous: bool = False,
) -> IntegrationSequenceCursor:
    """Validate and reserve the next sequence inside the caller transaction.

    Synchronous commands advance both cursors. An asynchronous product command
    advances only last_received_sequence; completion advances the other cursor.
    """
    if entity_type not in _ENTITY_TYPES:
        raise ValueError("Unsupported sequence entity type.")
    if not isinstance(source_id, str) or not source_id.strip():
        raise ValueError("source_id must not be empty.")
    if (
        isinstance(sequence_number, bool)
        or not isinstance(sequence_number, int)
        or sequence_number < 1
    ):
        raise ValueError("Sequence must be a positive integer.")
    if asynchronous and entity_type != "product":
        raise ValueError("Only product commands may be asynchronous.")

    cursor = _get_or_create_sequence_cursor(
        session,
        integration_client,
        entity_type=entity_type,
        source_id=source_id,
    )

    expected = cursor.last_received_sequence + 1

    if entity_type == "product":
        pending = session.scalar(
            select(IntegrationOperation)
            .where(
                IntegrationOperation.sequence_cursor_id == cursor.id,
                IntegrationOperation.state == "pending",
            )
            .with_for_update()
        )

        if pending is not None or (
            cursor.last_received_sequence > cursor.last_completed_sequence
        ):
            raise SequenceConflict(
                "sequence_in_progress",
                expected,
                pending.id if pending is not None else None,
            )

    if sequence_number < expected:
        raise SequenceConflict("stale_sequence", expected)

    if sequence_number > expected:
        raise SequenceConflict("sequence_gap", expected)

    cursor.last_received_sequence = sequence_number

    if not asynchronous:
        cursor.last_completed_sequence = sequence_number

    session.flush()
    return cursor


def create_pending_operation(
    session: Session,
    cursor: IntegrationSequenceCursor,
    record: IntegrationIdempotencyRecord,
    *,
    sequence_number: int,
) -> IntegrationOperation:
    """Persist a 202 operation and its replayable response atomically."""
    if cursor.entity_type != "product":
        raise ValueError("Only product commands may create pending operations.")
    if record.integration_client_id != cursor.integration_client_id:
        raise ValueError("Cursor and idempotency record belong to different clients.")
    if sequence_number != cursor.last_received_sequence:
        raise ValueError("Operation sequence does not match the reserved cursor.")
    if sequence_number <= cursor.last_completed_sequence:
        raise ValueError("Operation sequence has already been completed.")
    if record.state != "processing":
        raise ValueError("A new operation requires a processing idempotency record.")

    operation = IntegrationOperation(
        sequence_cursor=cursor,
        idempotency_record=record,
        sequence_number=sequence_number,
        state="pending",
    )
    session.add(operation)
    session.flush()

    record.state = "pending"
    record.response_status = 202
    record.response_body = {
        "operation_id": str(operation.id),
        "product_sequence": sequence_number,
        "state": "pending",
    }
    session.flush()

    return operation


def record_operation_attempt_failure(
    operation: IntegrationOperation,
    *,
    error_code: str,
    error_message: str | None = None,
) -> None:
    """Record a technical attempt failure without completing its sequence."""
    if operation.state != "pending":
        raise ValueError("Only pending operations can record attempt failures.")

    operation.last_error_code = error_code
    operation.last_error_message = error_message


def complete_operation(
    session: Session,
    operation_id: uuid.UUID,
    *,
    terminal_state: str,
    response_status: int,
    response_body: dict[str, Any] | list[Any],
    outcome_code: str | None = None,
    now: datetime | None = None,
) -> IntegrationOperation:
    """Complete a pending operation and advance its completion cursor."""
    if terminal_state not in _TERMINAL_STATES:
        raise ValueError("Invalid terminal operation state.")
    if not 200 <= response_status <= 599:
        raise ValueError("Invalid HTTP response status.")

    operation = session.scalar(
        select(IntegrationOperation)
        .where(IntegrationOperation.id == operation_id)
        .with_for_update()
    )
    if operation is None:
        raise ValueError("Integration operation not found.")
    if operation.state != "pending":
        raise ValueError("Integration operation is already terminal.")

    cursor = session.scalar(
        select(IntegrationSequenceCursor)
        .where(IntegrationSequenceCursor.id == operation.sequence_cursor_id)
        .with_for_update()
    )
    if cursor is None:
        raise RuntimeError("Operation sequence cursor is missing.")

    expected_completion = cursor.last_completed_sequence + 1
    if operation.sequence_number != expected_completion:
        raise RuntimeError("Operation completion would violate sequence ordering.")

    timestamp = now or datetime.now(UTC)
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise ValueError("Completion timestamp must be timezone-aware.")

    operation.state = terminal_state
    operation.outcome_code = outcome_code
    operation.completed_at = timestamp
    cursor.last_completed_sequence = operation.sequence_number

    record = session.get(
        IntegrationIdempotencyRecord,
        operation.idempotency_record_id,
    )
    if record is None:
        raise RuntimeError("Operation idempotency record is missing.")

    complete_idempotency_record(
        record,
        response_status=response_status,
        response_body=response_body,
    )
    session.flush()

    return operation
