from typing import Literal

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL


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

    postgres_host: str = "127.0.0.1"
    postgres_port: int = 5434
    postgres_db: str = "khoda_db"
    postgres_user: str = "khoda"
    postgres_password: SecretStr

    @model_validator(mode="after")
    def validate_csrf_secret(self):
        secret = self.csrf_secret_key.get_secret_value()

        if len(secret) < 32:
            raise ValueError("CSRF_SECRET_KEY deve ter pelo menos 32 caracteres.")

        if self.app_environment == "production" and (
            secret == "development-only-insecure-csrf-secret"
            or secret.startswith("replace-with-")
        ):
            raise ValueError("Configure uma CSRF_SECRET_KEY própria para produção.")

        return self

    @property
    def database_url(self) -> URL:
        return URL.create(
            drivername="postgresql+psycopg",
            username=self.postgres_user,
            password=self.postgres_password.get_secret_value(),
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        )


settings = Settings()
