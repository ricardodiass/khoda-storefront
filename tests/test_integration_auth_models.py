import importlib.util
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, event, inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import Base
from app.modules.integration_auth.models import (
    IntegrationClient,
    IntegrationCredential,
    IntegrationCredentialScope,
)


@pytest.fixture
def database():
    engine = create_engine("sqlite:///:memory:")
    event.listen(
        engine,
        "connect",
        lambda connection, _: connection.execute("PRAGMA foreign_keys=ON"),
    )
    IntegrationClient.__table__.create(engine)
    IntegrationCredential.__table__.create(engine)
    IntegrationCredentialScope.__table__.create(engine)

    with Session(engine) as session:
        yield session

    engine.dispose()


def make_credential(client, **overrides):
    values = {
        "integration_client": client,
        "key_id": "public-key-id",
        "secret_hash": b"x" * 32,
        "pepper_version": "v1",
        "label": "test credential",
        "created_at": datetime(2026, 1, 1, tzinfo=UTC),
        "expires_at": datetime(2027, 1, 1, tzinfo=UTC),
    }
    values.update(overrides)
    return IntegrationCredential(**values)


def test_integration_auth_models_are_registered_in_metadata():
    assert {
        "integration_clients",
        "integration_credentials",
        "integration_credential_scopes",
    }.issubset(Base.metadata.tables)


def test_client_and_credential_use_uuids_and_relationships(database):
    client = IntegrationClient(code="khoda-admin", name="Khoda Administrativo")
    credential = make_credential(client)
    scope = IntegrationCredentialScope(scope="catalog:write")
    credential.scopes.append(scope)
    database.add(client)
    database.commit()

    assert isinstance(client.id, uuid.UUID)
    assert isinstance(credential.id, uuid.UUID)
    assert credential.integration_client is client
    assert credential in client.credentials
    assert scope.credential is credential
    assert scope in credential.scopes
    assert client.is_active is True


def test_client_code_and_credential_key_id_are_unique(database):
    first_client = IntegrationClient(code="khoda-admin", name="Admin")
    database.add(first_client)
    database.commit()

    database.add(IntegrationClient(code="khoda-admin", name="Duplicate"))
    with pytest.raises(IntegrityError):
        database.flush()
    database.rollback()

    client = IntegrationClient(code="khoda-storefront", name="Storefront")
    database.add(client)
    database.flush()
    database.add_all(
        [
            make_credential(client, key_id="same-key"),
            make_credential(client, key_id="same-key"),
        ]
    )
    with pytest.raises(IntegrityError):
        database.flush()


def test_scope_composite_primary_key_prevents_duplicate_grants(database):
    client = IntegrationClient(code="khoda-admin", name="Admin")
    credential = make_credential(client)
    database.add_all([client, credential])
    database.flush()
    database.add_all(
        [
            IntegrationCredentialScope(
                credential_id=credential.id, scope="catalog:write"
            ),
            IntegrationCredentialScope(
                credential_id=credential.id, scope="catalog:write"
            ),
        ]
    )

    with pytest.raises(IntegrityError):
        database.flush()


@pytest.mark.parametrize(
    "code",
    ["", "khoda-admin ", "KHODA-ADMIN"],
)
def test_client_code_must_be_canonical(database, code):
    client = IntegrationClient(code=code, name="Admin")
    database.add(client)

    with pytest.raises(IntegrityError):
        database.flush()


@pytest.mark.parametrize("scope", ["", " catalog:read", "CATALOG:READ"])
def test_scope_must_be_canonical(database, scope):
    client = IntegrationClient(code="khoda-admin", name="Admin")
    credential = make_credential(client)
    database.add_all([client, credential])
    database.flush()
    database.add(IntegrationCredentialScope(credential=credential, scope=scope))

    with pytest.raises(IntegrityError):
        database.flush()


def test_credential_requires_exactly_32_hash_bytes(database):
    client = IntegrationClient(code="khoda-admin", name="Admin")
    database.add_all([client, make_credential(client, secret_hash=b"x" * 31)])

    with pytest.raises(IntegrityError):
        database.flush()


@pytest.mark.parametrize(
    ("created_at", "expires_at", "revoked_at"),
    [
        (
            datetime(2026, 1, 1, tzinfo=UTC),
            datetime(2026, 1, 1, tzinfo=UTC),
            None,
        ),
        (
            datetime(2026, 1, 1, tzinfo=UTC),
            datetime(2025, 12, 31, tzinfo=UTC),
            None,
        ),
        (
            datetime(2026, 1, 1, tzinfo=UTC),
            datetime(2027, 1, 1, tzinfo=UTC),
            datetime(2025, 12, 31, tzinfo=UTC),
        ),
    ],
)
def test_credential_rejects_invalid_dates(database, created_at, expires_at, revoked_at):
    client = IntegrationClient(code="khoda-admin", name="Admin")
    database.add_all(
        [
            client,
            make_credential(
                client,
                created_at=created_at,
                expires_at=expires_at,
                revoked_at=revoked_at,
            ),
        ]
    )

    with pytest.raises(IntegrityError):
        database.flush()


def test_client_delete_is_restricted_and_credential_delete_cascades_scopes(database):
    client = IntegrationClient(code="khoda-admin", name="Admin")
    credential = make_credential(client)
    credential.scopes.append(IntegrationCredentialScope(scope="catalog:read"))
    database.add(client)
    database.commit()

    database.delete(client)
    with pytest.raises(IntegrityError):
        database.flush()
    database.rollback()

    credential = database.query(IntegrationCredential).one()
    credential_id = credential.id
    database.delete(credential)
    database.commit()

    assert (
        database.query(IntegrationCredentialScope)
        .filter_by(credential_id=credential_id)
        .count()
        == 0
    )


def test_invalid_foreign_keys_are_rejected(database):
    database.add(
        IntegrationCredential(
            integration_client_id=uuid.uuid4(),
            key_id="orphan-key",
            secret_hash=b"x" * 32,
            pepper_version="v1",
            label="orphan",
            created_at=datetime(2026, 1, 1, tzinfo=UTC),
            expires_at=datetime(2027, 1, 1, tzinfo=UTC),
        )
    )

    with pytest.raises(IntegrityError):
        database.flush()


def test_migration_upgrade_and_downgrade_preserve_existing_records():
    migration_path = (
        Path(__file__).parents[1]
        / "migrations"
        / "versions"
        / "31b4a7d9c2e8_add_integration_auth_tables.py"
    )
    spec = importlib.util.spec_from_file_location(
        "integration_auth_migration", migration_path
    )
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "CREATE TABLE existing_records (id INTEGER PRIMARY KEY, name TEXT NOT NULL)"
        )
        connection.exec_driver_sql(
            "INSERT INTO existing_records (id, name) VALUES (1, 'preserve me')"
        )

        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()

        assert {
            "integration_clients",
            "integration_credentials",
            "integration_credential_scopes",
            "existing_records",
        }.issubset(inspect(connection).get_table_names())
        assert (
            connection.exec_driver_sql(
                "SELECT name FROM existing_records WHERE id = 1"
            ).scalar_one()
            == "preserve me"
        )

        with Operations.context(MigrationContext.configure(connection)):
            migration.downgrade()

        assert not {
            "integration_clients",
            "integration_credentials",
            "integration_credential_scopes",
        }.intersection(inspect(connection).get_table_names())
        assert (
            connection.exec_driver_sql(
                "SELECT name FROM existing_records WHERE id = 1"
            ).scalar_one()
            == "preserve me"
        )

    engine.dispose()
