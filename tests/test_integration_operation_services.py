import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.modules.integration_auth.models import IntegrationClient
from app.modules.integration_auth.operation_services import (
    IdempotencyKeyReused,
    IdempotencyRequestInProgress,
    InvalidIdempotencyKey,
    SequenceConflict,
    build_request_fingerprint,
    claim_idempotency_record,
    complete_idempotency_record,
    complete_operation,
    create_pending_operation,
    record_operation_attempt_failure,
    reserve_sequence,
)
from app.modules.integration_auth.operations import (
    IntegrationIdempotencyRecord,
    IntegrationOperation,
    IntegrationSequenceCursor,
)


@pytest.fixture
def database():
    engine = create_engine("sqlite:///:memory:")
    event.listen(
        engine,
        "connect",
        lambda connection, _: connection.execute("PRAGMA foreign_keys=ON"),
    )

    for model in (
        IntegrationClient,
        IntegrationSequenceCursor,
        IntegrationIdempotencyRecord,
        IntegrationOperation,
    ):
        model.__table__.create(engine)

    with Session(engine) as session:
        yield session

    engine.dispose()


@pytest.fixture
def client(database):
    value = IntegrationClient(
        code="khoda-admin",
        name="Khoda Administrativo",
    )
    database.add(value)
    database.flush()
    return value


def claim(database, client, key="request-1", payload=None):
    return claim_idempotency_record(
        database,
        client,
        key=key,
        method="PUT",
        path="/api/integrations/v1/products/123",
        payload=payload or {"product_sequence": 1},
    )


def cursor_for(database, client, entity="product"):
    return database.scalar(
        select(IntegrationSequenceCursor).where(
            IntegrationSequenceCursor.integration_client_id == client.id,
            IntegrationSequenceCursor.entity_type == entity,
            IntegrationSequenceCursor.source_id == "123",
        )
    )


def test_fingerprint_is_deterministic_and_uses_logical_client(client):
    first = build_request_fingerprint(
        client,
        method="put",
        path="/api/integrations/v1/products/123",
        payload={"name": "Tênis", "product_sequence": 1},
    )
    second = build_request_fingerprint(
        client,
        method="PUT",
        path="/api/integrations/v1/products/123",
        payload={"product_sequence": 1, "name": "Tênis"},
    )

    assert first == second
    assert len(first) == 32


@pytest.mark.parametrize(
    "key",
    ["", " ", "contains space", "á", "line\nbreak", "x" * 256],
)
def test_invalid_idempotency_keys_are_rejected(database, client, key):
    with pytest.raises(InvalidIdempotencyKey):
        claim(database, client, key=key)


def test_fingerprint_rejects_invalid_method_path_and_payload(client):
    with pytest.raises(ValueError):
        build_request_fingerprint(
            client, method="GET", path="/products/123", payload={}
        )

    with pytest.raises(ValueError):
        build_request_fingerprint(
            client, method="PUT", path="/products/123?active=true", payload={}
        )

    with pytest.raises(ValueError):
        build_request_fingerprint(
            client, method="PUT", path="/products/123", payload={"value": object()}
        )


def test_same_key_and_fingerprint_replays_original_response(database, client):
    original = claim(database, client, payload={"product_sequence": 1})
    assert original.replay is False

    complete_idempotency_record(
        original.record,
        response_status=200,
        response_body={"state": "completed"},
    )
    database.commit()

    replay = claim(database, client, payload={"product_sequence": 1})

    assert replay.replay is True
    assert replay.record.id == original.record.id
    assert replay.record.response_status == 200
    assert replay.record.response_body == {"state": "completed"}


def test_same_key_with_different_payload_is_rejected(database, client):
    claim(database, client, payload={"product_sequence": 1})

    with pytest.raises(IdempotencyKeyReused):
        claim(database, client, payload={"product_sequence": 2})


def test_same_key_while_processing_is_rejected(database, client):
    claim(database, client)

    with pytest.raises(IdempotencyRequestInProgress):
        claim(database, client)


def test_same_key_can_be_used_by_different_logical_clients(database, client):
    other = IntegrationClient(
        code="khoda-another-system",
        name="Other system",
    )
    database.add(other)
    database.flush()

    first = claim(database, client, key="shared-key")
    second = claim(database, other, key="shared-key")

    assert first.record.id != second.record.id


def test_three_sequence_streams_are_independent(database, client):
    for entity in ("brand", "category", "product"):
        reserve_sequence(
            database,
            client,
            entity_type=entity,
            source_id="123",
            sequence_number=1,
        )

    database.commit()

    for entity in ("brand", "category", "product"):
        cursor = cursor_for(database, client, entity)

        assert cursor is not None
        assert cursor.last_received_sequence == 1
        assert cursor.last_completed_sequence == 1


def test_synchronous_sequence_advances_both_cursors(database, client):
    cursor = reserve_sequence(
        database,
        client,
        entity_type="brand",
        source_id="brand:123",
        sequence_number=1,
    )
    database.commit()

    assert cursor.last_received_sequence == 1
    assert cursor.last_completed_sequence == 1


def test_sequence_gap_does_not_consume_number(database, client):
    with pytest.raises(SequenceConflict) as error:
        reserve_sequence(
            database,
            client,
            entity_type="category",
            source_id="category:123",
            sequence_number=2,
        )

    assert error.value.code == "sequence_gap"
    assert error.value.next_expected_sequence == 1

    # Rejected requests must be rolled back by the caller.
    database.rollback()
    assert cursor_for(database, client, "category") is None


def test_stale_sequence_returns_next_expected_number(database, client):
    reserve_sequence(
        database,
        client,
        entity_type="brand",
        source_id="brand:123",
        sequence_number=1,
    )
    database.commit()

    with pytest.raises(SequenceConflict) as error:
        reserve_sequence(
            database,
            client,
            entity_type="brand",
            source_id="brand:123",
            sequence_number=1,
        )

    assert error.value.code == "stale_sequence"
    assert error.value.next_expected_sequence == 2
    database.rollback()


def test_invalid_sequence_values_are_rejected(database, client):
    for value in (0, -1, True, 1.5):
        with pytest.raises(ValueError):
            reserve_sequence(
                database,
                client,
                entity_type="product",
                source_id="123",
                sequence_number=value,
            )

    with pytest.raises(ValueError):
        reserve_sequence(
            database,
            client,
            entity_type="supplier",
            source_id="123",
            sequence_number=1,
        )

    with pytest.raises(ValueError):
        reserve_sequence(
            database,
            client,
            entity_type="product",
            source_id=" ",
            sequence_number=1,
        )

    with pytest.raises(ValueError):
        reserve_sequence(
            database,
            client,
            entity_type="brand",
            source_id="123",
            sequence_number=1,
            asynchronous=True,
        )


def test_async_product_reservation_blocks_next_sequence(database, client):
    request = claim(database, client)
    cursor = reserve_sequence(
        database,
        client,
        entity_type="product",
        source_id="123",
        sequence_number=1,
        asynchronous=True,
    )
    operation = create_pending_operation(
        database,
        cursor,
        request.record,
        sequence_number=1,
    )
    database.commit()

    assert operation.state == "pending"
    assert request.record.state == "pending"
    assert cursor.last_received_sequence == 1
    assert cursor.last_completed_sequence == 0

    replay = claim(database, client)
    assert replay.replay is True
    assert replay.record.response_status == 202
    assert replay.record.response_body["operation_id"] == str(operation.id)

    claim(
        database,
        client,
        key="request-2",
        payload={"product_sequence": 2},
    )

    with pytest.raises(SequenceConflict) as error:
        reserve_sequence(
            database,
            client,
            entity_type="product",
            source_id="123",
            sequence_number=2,
        )

    assert error.value.code == "sequence_in_progress"
    assert error.value.operation_id == operation.id
    database.rollback()


def test_technical_failure_keeps_operation_and_sequence_pending(database, client):
    request = claim(database, client)
    cursor = reserve_sequence(
        database,
        client,
        entity_type="product",
        source_id="123",
        sequence_number=1,
        asynchronous=True,
    )
    operation = create_pending_operation(
        database, cursor, request.record, sequence_number=1
    )

    record_operation_attempt_failure(
        operation,
        error_code="upstream_timeout",
        error_message="The remote result is unknown.",
    )
    database.commit()

    assert operation.state == "pending"
    assert operation.last_error_code == "upstream_timeout"
    assert cursor.last_received_sequence == 1
    assert cursor.last_completed_sequence == 0


def test_completed_operation_advances_cursor_and_releases_next_command(
    database, client
):
    request = claim(database, client)
    cursor = reserve_sequence(
        database,
        client,
        entity_type="product",
        source_id="123",
        sequence_number=1,
        asynchronous=True,
    )
    operation = create_pending_operation(
        database, cursor, request.record, sequence_number=1
    )
    operation_id = operation.id
    database.commit()

    completed = complete_operation(
        database,
        operation_id,
        terminal_state="completed",
        response_status=200,
        response_body={"state": "completed"},
    )
    database.commit()

    assert completed.state == "completed"
    assert completed.completed_at is not None
    assert cursor.last_received_sequence == 1
    assert cursor.last_completed_sequence == 1

    replay = claim(database, client)
    assert replay.replay is True
    assert replay.record.response_status == 200

    next_request = claim(
        database,
        client,
        key="request-2",
        payload={"product_sequence": 2},
    )
    next_cursor = reserve_sequence(
        database,
        client,
        entity_type="product",
        source_id="123",
        sequence_number=2,
    )
    complete_idempotency_record(
        next_request.record,
        response_status=200,
        response_body={"state": "completed"},
    )
    database.commit()

    assert next_cursor.last_received_sequence == 2
    assert next_cursor.last_completed_sequence == 2


@pytest.mark.parametrize("terminal_state", ["blocked", "awaiting_compliance"])
def test_business_terminal_results_consume_sequence(
    database, client, terminal_state
):
    request = claim(database, client)
    cursor = reserve_sequence(
        database,
        client,
        entity_type="product",
        source_id="123",
        sequence_number=1,
        asynchronous=True,
    )
    operation = create_pending_operation(
        database, cursor, request.record, sequence_number=1
    )
    operation_id = operation.id
    database.commit()

    complete_operation(
        database,
        operation_id,
        terminal_state=terminal_state,
        response_status=200,
        response_body={"state": terminal_state},
        outcome_code=terminal_state,
    )
    database.commit()

    assert cursor.last_received_sequence == 1
    assert cursor.last_completed_sequence == 1
    assert operation.state == terminal_state


def test_transaction_rollback_does_not_consume_sequence(database, client):
    reserve_sequence(
        database,
        client,
        entity_type="brand",
        source_id="brand:123",
        sequence_number=1,
    )
    database.rollback()

    assert cursor_for(database, client, "brand") is None


def test_operation_rejects_duplicate_sequence_and_idempotency_record(
    database, client
):
    cursor = IntegrationSequenceCursor(
        integration_client=client,
        entity_type="product",
        source_id="123",
    )
    first_record = claim(database, client, key="request-1").record
    second_record = claim(database, client, key="request-2").record
    database.add(cursor)
    database.flush()

    database.add(
        IntegrationOperation(
            sequence_cursor=cursor,
            idempotency_record=first_record,
            sequence_number=1,
        )
    )
    database.commit()

    database.add(
        IntegrationOperation(
            sequence_cursor=cursor,
            idempotency_record=second_record,
            sequence_number=1,
        )
    )

    with pytest.raises(IntegrityError):
        database.flush()

    database.rollback()
