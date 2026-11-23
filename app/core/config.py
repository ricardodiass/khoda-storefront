import hmac
import re
from typing import Literal

from pydantic import AliasChoices, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL, make_url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Khoda Storefront"
    app_version: str = "0.1.0"
    app_debug: bool = False
    app_environment: Literal["development", "production"] = "development"
    csrf_secret_key: SecretStr = SecretStr("development-only-insecure-csrf-secret")
    m2m_pepper_keys: dict[str, SecretStr] | None = Field(
        default=None,
        validation_alias=AliasChoices("M2M_PEPPER_KEYS", "m2m_pepper_keys"),
    )
    m2m_current_pepper_version: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "M2M_CURRENT_PEPPER_VERSION", "m2m_current_pepper_version"
        ),
    )

    database_url_override: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("DATABASE_URL", "database_url_override"),
    )

    postgres_host: str = "127.0.0.1"
    postgres_port: int = 5434
    postgres_db: str = "khoda_db"
    postgres_user: str = "khoda"
    postgres_password: SecretStr | None = None

    object_storage_endpoint_url: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "OBJECT_STORAGE_ENDPOINT_URL",
            "object_storage_endpoint_url",
        ),
    )
    object_storage_bucket: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "OBJECT_STORAGE_BUCKET",
            "object_storage_bucket",
        ),
    )
    object_storage_access_key_id: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "OBJECT_STORAGE_ACCESS_KEY_ID",
            "object_storage_access_key_id",
        ),
    )
    object_storage_secret_access_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "OBJECT_STORAGE_SECRET_ACCESS_KEY",
            "object_storage_secret_access_key",
        ),
    )
    object_storage_region: str = Field(
        default="auto",
        validation_alias=AliasChoices(
            "OBJECT_STORAGE_REGION",
            "object_storage_region",
        ),
    )

    @model_validator(mode="after")
    def validate_settings(self):
        secret = self.csrf_secret_key.get_secret_value()

        if len(secret) < 32:
            raise ValueError("CSRF_SECRET_KEY deve ter pelo menos 32 caracteres.")

        if self.app_environment == "production" and (
            secret == "development-only-insecure-csrf-secret"
            or secret.startswith("replace-with-")
        ):
            raise ValueError("Configure uma CSRF_SECRET_KEY própria para produção.")

        pepper_keys = self.m2m_pepper_keys or {}
        current_pepper_version = self.m2m_current_pepper_version

        if self.app_environment == "production" and (
            not pepper_keys or current_pepper_version is None
        ):
            raise ValueError(
                "Configure M2M_PEPPER_KEYS e M2M_CURRENT_PEPPER_VERSION em produção."
            )

        if bool(pepper_keys) != (current_pepper_version is not None):
            raise ValueError(
                "Configure M2M_PEPPER_KEYS e M2M_CURRENT_PEPPER_VERSION juntos."
            )

        if (
            current_pepper_version is not None
            and current_pepper_version not in pepper_keys
        ):
            raise ValueError(
                "M2M_CURRENT_PEPPER_VERSION deve existir em M2M_PEPPER_KEYS."
            )

        for version, pepper in pepper_keys.items():
            pepper_value = pepper.get_secret_value()

            if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,31}", version):
                raise ValueError(
                    "As versões em M2M_PEPPER_KEYS devem estar em formato "
                    "canônico minúsculo e conter até 32 caracteres."
                )

            if not re.fullmatch(r"[0-9a-fA-F]{64}", pepper_value):
                raise ValueError(
                    f"A chave M2M da versão {version!r} deve conter "
                    "exatamente 64 caracteres hexadecimais."
                )

            if hmac.compare_digest(bytes.fromhex(pepper_value), secret.encode("utf-8")):
                raise ValueError("M2M_PEPPER_KEYS não pode reutilizar CSRF_SECRET_KEY.")

        if self.database_url_override is None and self.postgres_password is None:
            raise ValueError("Configure DATABASE_URL ou POSTGRES_PASSWORD.")

        storage_configured = any(
            (
                self.object_storage_endpoint_url,
                self.object_storage_bucket,
                self.object_storage_access_key_id,
                self.object_storage_secret_access_key,
            )
        )
        if storage_configured and not all(
            (
                self.object_storage_bucket,
                self.object_storage_access_key_id,
                self.object_storage_secret_access_key,
            )
        ):
            raise ValueError(
                "OBJECT_STORAGE_BUCKET, OBJECT_STORAGE_ACCESS_KEY_ID e "
                "OBJECT_STORAGE_SECRET_ACCESS_KEY devem ser configurados juntos."
            )

        return self

    @property
    def database_url(self) -> URL:
        if self.database_url_override is not None:
            url = make_url(self.database_url_override.get_secret_value())

            if url.drivername in ("postgres", "postgresql"):
                url = url.set(drivername="postgresql+psycopg")

            if url.drivername != "postgresql+psycopg":
                raise ValueError("DATABASE_URL deve utilizar PostgreSQL com psycopg.")

            if self.app_environment == "production":
                sslmode = url.query.get("sslmode")

                if sslmode not in ("require", "verify-ca", "verify-full"):
                    query = dict(url.query)
                    query["sslmode"] = "require"
                    url = url.set(query=query)

            return url

        if self.postgres_password is None:
            raise ValueError("POSTGRES_PASSWORD não configurada.")

        return URL.create(
            drivername="postgresql+psycopg",
            username=self.postgres_user,
            password=self.postgres_password.get_secret_value(),
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        )


settings = Settings()
