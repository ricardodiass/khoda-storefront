import pytest
from pydantic import SecretStr, ValidationError

from app.core.config import Settings

CSRF_SECRET = SecretStr("test-csrf-secret-key-with-more-than-32-characters")


def create_settings(**overrides):
    values = {
        "_env_file": None,
        "csrf_secret_key": CSRF_SECRET,
        "postgres_password": SecretStr("local-test-password"),
    }
    values.update(overrides)
    return Settings(**values)


def test_local_postgres_configuration_remains_supported():
    settings = create_settings()

    url = settings.database_url

    assert url.drivername == "postgresql+psycopg"
    assert url.username == "khoda"
    assert url.password == "local-test-password"
    assert url.host == "127.0.0.1"
    assert url.port == 5434
    assert url.database == "khoda_db"


def test_neon_database_url_is_supported():
    settings = create_settings(
        database_url_override=SecretStr(
            "postgresql://khoda:neon-test-password"
            "@ep-example.neon.tech/khoda?sslmode=require"
        ),
    )

    url = settings.database_url

    assert url.drivername == "postgresql+psycopg"
    assert url.host == "ep-example.neon.tech"
    assert url.database == "khoda"
    assert url.query["sslmode"] == "require"


def test_production_database_url_requires_ssl():
    settings = create_settings(
        app_environment="production",
        database_url_override=SecretStr(
            "postgresql://khoda:neon-test-password@ep-example.neon.tech/khoda"
        ),
    )

    assert settings.database_url.query["sslmode"] == "require"


def test_production_preserves_stronger_ssl_mode():
    settings = create_settings(
        app_environment="production",
        database_url_override=SecretStr(
            "postgresql://khoda:neon-test-password"
            "@ep-example.neon.tech/khoda?sslmode=verify-full"
        ),
    )

    assert settings.database_url.query["sslmode"] == "verify-full"


def test_database_url_rejects_non_postgres_driver():
    settings = create_settings(
        database_url_override=SecretStr("sqlite:///khoda.db"),
    )

    with pytest.raises(ValueError, match="PostgreSQL"):
        _ = settings.database_url


def test_database_configuration_is_required():
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            csrf_secret_key=CSRF_SECRET,
        )


def test_database_url_environment_variable_is_supported(monkeypatch):
    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql://khoda:neon-test-password"
        "@ep-example.neon.tech/khoda?sslmode=require",
    )

    settings = Settings(
        _env_file=None,
        csrf_secret_key=CSRF_SECRET,
    )

    assert settings.database_url.host == "ep-example.neon.tech"
    assert settings.database_url.drivername == "postgresql+psycopg"
    assert settings.database_url.query["sslmode"] == "require"
