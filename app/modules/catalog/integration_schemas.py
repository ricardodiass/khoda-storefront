from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class IntegrationPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BrandSyncPayload(IntegrationPayload):
    schema_version: Literal["1.0"]
    operation: Literal["catalog_sync"]
    brand_sequence: Annotated[int, Field(strict=True, ge=1)]
    name: Annotated[str, Field(min_length=1, max_length=120)]
    slug: Annotated[str, Field(min_length=1, max_length=140)]
    is_active: bool

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("O nome da marca não pode ficar vazio.")
        return value

    @field_validator("slug")
    @classmethod
    def validate_slug(cls, value: str) -> str:
        if value != value.strip() or value != value.lower():
            raise ValueError("O slug deve estar em minúsculas e sem espaços externos.")
        if not value:
            raise ValueError("O slug não pode ficar vazio.")
        return value


class CategoryParentReference(IntegrationPayload):
    source_id: Annotated[str, Field(min_length=1, max_length=255)]

    @field_validator("source_id")
    @classmethod
    def validate_source_id(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("A referência da categoria pai não pode ficar vazia.")
        return value


class CategorySyncPayload(IntegrationPayload):
    schema_version: Literal["1.0"]
    operation: Literal["catalog_sync"]
    category_sequence: Annotated[int, Field(strict=True, ge=1)]
    name: Annotated[str, Field(min_length=1, max_length=120)]
    description: str | None = None
    parent: CategoryParentReference | None
    is_active: bool

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("O nome da categoria não pode ficar vazio.")
        return value
