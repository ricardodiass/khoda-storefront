from typing import Literal

from pydantic import SecretStr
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

    postgres_host: str = "127.0.0.1"
    postgres_port: int = 5434
    postgres_db: str = "khoda_db"
    postgres_user: str = "khoda"
    postgres_password: SecretStr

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
