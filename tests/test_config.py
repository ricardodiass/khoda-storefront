
import pytest
from pydantic import SecretStr, ValidationError

from app.core.config import Settings

CSRF_SECRET = SecretStr("test-csrf-secret-key-with-more-than-32-characters")
M2M_PEPPER = "0123456789abcdef" * 4


def production_pepper_settings():
    return {
        "m2m_pepper_keys": {"v1": SecretStr(M2M_PEPPER)},
        "m2m_current_pepper_version": "v1",
    }


def create_settings(**overrides):
    values = {
        "_env_file": None,
        "csrf_secret_key": CSRF_SECRET,
        "postgres_password": SecretStr("local-test-password"),
    }
    values.update(overrides)
    return Settings(**values)


def test_local_postgres_configuration_remains_supported(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)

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
        **production_pepper_settings(),
        database_url_override=SecretStr(
            "postgresql://khoda:neon-test-password@ep-example.neon.tech/khoda"
        ),
    )

    assert settings.database_url.query["sslmode"] == "require"


def test_production_preserves_stronger_ssl_mode():
    settings = create_settings(
        app_environment="production",
        **production_pepper_settings(),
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


def test_database_configuration_is_required(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)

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


def test_development_allows_missing_m2m_pepper():
    settings = create_settings()

    assert settings.m2m_pepper_keys is None
    assert settings.m2m_current_pepper_version is None


def test_production_requires_m2m_pepper():
    with pytest.raises(ValidationError, match="M2M_PEPPER_KEYS"):
        create_settings(app_environment="production")


def test_configured_current_pepper_version_must_exist():
    with pytest.raises(ValidationError, match="deve existir"):
        create_settings(
            m2m_pepper_keys={"v1": SecretStr(M2M_PEPPER)},
            m2m_current_pepper_version="v2",
        )


@pytest.mark.parametrize(
    "pepper",
    ["too-short", "g" * 64, "A" * 62],
)
def test_m2m_pepper_must_be_64_hexadecimal_characters(pepper):
    with pytest.raises(ValidationError, match="64 caracteres hexadecimais"):
        create_settings(
            m2m_pepper_keys={"v1": SecretStr(pepper)},
            m2m_current_pepper_version="v1",
        )


def test_m2m_pepper_must_not_match_csrf_secret():
    shared_secret = "a" * 32
    pepper = shared_secret.encode("utf-8").hex()

    assert pepper != shared_secret

    with pytest.raises(ValidationError, match="não pode reutilizar"):
        create_settings(
            csrf_secret_key=SecretStr(shared_secret),
            m2m_pepper_keys={"v1": SecretStr(pepper)},
            m2m_current_pepper_version="v1",
        )


def test_m2m_pepper_is_masked_in_settings_representation():
    settings = create_settings(
        m2m_pepper_keys={"v1": SecretStr(M2M_PEPPER)},
        m2m_current_pepper_version="v1",
    )

    assert M2M_PEPPER not in repr(settings)
    assert "**********" in repr(settings)


def test_m2m_pepper_keyring_loads_from_json_environment(monkeypatch):
    monkeypatch.setenv("M2M_PEPPER_KEYS", '{"v1":"' + M2M_PEPPER + '"}')
    monkeypatch.setenv("M2M_CURRENT_PEPPER_VERSION", "v1")

    settings = create_settings()

    assert settings.m2m_current_pepper_version == "v1"
    assert settings.m2m_pepper_keys["v1"].get_secret_value() == M2M_PEPPER
