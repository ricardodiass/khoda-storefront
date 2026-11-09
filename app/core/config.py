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

    database_url_override: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("DATABASE_URL", "database_url_override"),
    )

    postgres_host: str = "127.0.0.1"
    postgres_port: int = 5434
    postgres_db: str = "khoda_db"
    postgres_user: str = "khoda"
    postgres_password: SecretStr | None = None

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

        if self.database_url_override is None and self.postgres_password is None:
            raise ValueError("Configure DATABASE_URL ou POSTGRES_PASSWORD.")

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
