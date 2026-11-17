import importlib.util
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, event, inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.modules.integration_auth.models import IntegrationClient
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


def make_client():
    return IntegrationClient(code="khoda-admin", name="Khoda Administrativo")


def make_cursor(client, entity_type="product", source_id="123"):
    return IntegrationSequenceCursor(
        integration_client=client,
        entity_type=entity_type,
        source_id=source_id,
    )


def make_record(client, key="request-1"):
    return IntegrationIdempotencyRecord(
        integration_client=client,
        idempotency_key=key,
        fingerprint=b"x" * 32,
        request_method="PUT",
        request_path="/api/integrations/v1/products/123",
    )


def test_three_sequence_streams_are_independent(database):
    client = make_client()
    database.add(client)
    database.flush()

    cursors = [
        make_cursor(client, entity, "123")
        for entity in ("brand", "category", "product")
    ]
    database.add_all(cursors)
    database.commit()

    assert len({cursor.id for cursor in cursors}) == 3
    assert all(cursor.last_received_sequence == 0 for cursor in cursors)
    assert all(cursor.last_completed_sequence == 0 for cursor in cursors)


def test_sequence_cursor_is_unique_per_client_entity_and_source(database):
    client = make_client()
    database.add(client)
    database.flush()

    database.add(make_cursor(client))
    database.flush()
    database.add(make_cursor(client))

    with pytest.raises(IntegrityError):
        database.flush()

    database.rollback()


@pytest.mark.parametrize(
    "overrides",
    [
        {"entity_type": "supplier"},
        {"source_id": " "},
        {"last_received_sequence": -1},
        {"last_received_sequence": 1, "last_completed_sequence": 2},
    ],
)
def test_sequence_cursor_rejects_invalid_values(database, overrides):
    client = make_client()
    database.add(client)
    database.flush()

    values = {
        "integration_client": client,
        "entity_type": "product",
        "source_id": "123",
    }
    values.update(overrides)
    database.add(IntegrationSequenceCursor(**values))

    with pytest.raises(IntegrityError):
        database.flush()

    database.rollback()


def test_idempotency_key_is_unique_per_logical_client(database):
    first = make_client()
    second = IntegrationClient(code="khoda-storefront", name="Storefront")
    database.add_all([first, second])
    database.flush()

    database.add_all([
        make_record(first, "shared-key"),
        make_record(second, "shared-key"),
    ])
    database.commit()

    database.add(make_record(first, "shared-key"))
    with pytest.raises(IntegrityError):
        database.flush()

    database.rollback()


@pytest.mark.parametrize(
    "overrides",
    [
        {"idempotency_key": ""},
        {"fingerprint": b"x" * 31},
        {"state": "failed"},
        {"request_method": ""},
    ],
)
def test_idempotency_record_rejects_invalid_values(database, overrides):
    client = make_client()
    database.add(client)
    database.flush()

    values = {
        "integration_client": client,
        "idempotency_key": "request-1",
        "fingerprint": b"x" * 32,
        "request_method": "PUT",
        "request_path": "/api/integrations/v1/products/123",
    }
    values.update(overrides)
    database.add(IntegrationIdempotencyRecord(**values))

    with pytest.raises(IntegrityError):
        database.flush()

    database.rollback()


def test_only_one_pending_operation_is_allowed_per_cursor(database):
    client = make_client()
    cursor = make_cursor(client)
    first_record = make_record(client, "request-1")
    second_record = make_record(client, "request-2")

    database.add_all([client, cursor, first_record, second_record])
    database.flush()

    database.add(
        IntegrationOperation(
            sequence_cursor=cursor,
            idempotency_record=first_record,
            sequence_number=1,
        )
    )
    database.flush()

    database.add(
        IntegrationOperation(
            sequence_cursor=cursor,
            idempotency_record=second_record,
            sequence_number=2,
        )
    )

    with pytest.raises(IntegrityError):
        database.flush()

    database.rollback()


def test_migration_upgrade_and_downgrade():
    migration_path = (
        Path(__file__).parents[1]
        / "migrations"
        / "versions"
        / "06b175ba4235_add_integration_sequencing_and_.py"
    )
    spec = importlib.util.spec_from_file_location(
        "integration_operations_migration", migration_path
    )
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    engine = create_engine("sqlite:///:memory:")

    with engine.begin() as connection:
        connection.exec_driver_sql(
            "CREATE TABLE integration_clients (id CHAR(32) PRIMARY KEY)"
        )
        connection.exec_driver_sql(
            "CREATE TABLE existing_records (id INTEGER PRIMARY KEY)"
        )
        connection.exec_driver_sql(
            "INSERT INTO existing_records (id) VALUES (1)"
        )

        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()

        expected = {
            "integration_idempotency_records",
            "integration_sequence_cursors",
            "integration_operations",
            "existing_records",
        }
        assert expected.issubset(inspect(connection).get_table_names())

        with Operations.context(MigrationContext.configure(connection)):
            migration.downgrade()

        tables = set(inspect(connection).get_table_names())
        assert not {
            "integration_idempotency_records",
            "integration_sequence_cursors",
            "integration_operations",
        }.intersection(tables)
        assert "existing_records" in tables

    engine.dispose()
