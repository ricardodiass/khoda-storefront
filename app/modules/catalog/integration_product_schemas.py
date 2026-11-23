import re
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import Field, field_validator, model_validator

from app.modules.catalog.integration_schemas import (
    CategoryParentReference,
    IntegrationPayload,
)

_DECIMAL_PATTERN = re.compile(r"^(?:0|[1-9][0-9]*)(?:\.[0-9]{1,2})?$")


def validate_decimal_string(
    value: str,
    *,
    max_integer_digits: int,
) -> str:
    if not _DECIMAL_PATTERN.fullmatch(value):
        raise ValueError(
            "O valor deve ser uma string decimal com até duas casas decimais."
        )

    integer_part = value.split(".", maxsplit=1)[0]
    if len(integer_part) > max_integer_digits:
        raise ValueError("O valor excede a precisão permitida.")

    if Decimal(value) <= 0:
        raise ValueError("O valor deve ser maior que zero.")

    return value


class ProductSizePayload(IntegrationPayload):
    system: Literal["BR", "US", "EU", "UK"]
    value: Annotated[str, Field(min_length=1, max_length=6)]

    @field_validator("value")
    @classmethod
    def validate_value(cls, value: str) -> str:
        return validate_decimal_string(value, max_integer_digits=3)


class ProductPricePayload(IntegrationPayload):
    amount: Annotated[str, Field(min_length=1, max_length=13)]
    currency: Literal["BRL"]

    @field_validator("amount")
    @classmethod
    def validate_amount(cls, value: str) -> str:
        return validate_decimal_string(value, max_integer_digits=10)


class ProductVariantSyncPayload(IntegrationPayload):
    source_id: Annotated[str, Field(min_length=1, max_length=255)]
    sku: Annotated[str, Field(min_length=1, max_length=80)]
    size: ProductSizePayload
    color: Annotated[str, Field(min_length=1, max_length=60)]
    fulfillment_mode: Literal["OWN_STOCK", "SUPPLIER_DIRECT"]
    price: ProductPricePayload
    compare_at_price: ProductPricePayload | None
    is_active: Annotated[bool, Field(strict=True)]

    @field_validator("source_id")
    @classmethod
    def validate_source_id(cls, value: str) -> str:
        if value != value.strip():
            raise ValueError("O identificador externo não pode ter espaços externos.")
        return value

    @field_validator("sku")
    @classmethod
    def validate_sku(cls, value: str) -> str:
        if value != value.strip() or value != value.upper():
            raise ValueError("O SKU deve estar em maiúsculas e sem espaços externos.")
        return value

    @field_validator("color")
    @classmethod
    def validate_color(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("A cor não pode ficar vazia.")
        return value

    @model_validator(mode="after")
    def validate_compare_at_price(self):
        if self.compare_at_price is not None:
            if self.compare_at_price.currency != self.price.currency:
                raise ValueError("As moedas dos preços devem ser iguais.")
            if Decimal(self.compare_at_price.amount) < Decimal(self.price.amount):
                raise ValueError("O preço comparativo não pode ser menor que o atual.")
        return self



class SupplierReferencePayload(IntegrationPayload):
    source_id: Annotated[str, Field(min_length=1, max_length=255)]

    @field_validator("source_id")
    @classmethod
    def validate_source_id(cls, value: str) -> str:
        if value != value.strip():
            raise ValueError("O identificador externo não pode ter espaços externos.")
        return value


class ProductVariantOfferSyncPayload(IntegrationPayload):
    variant_source_id: Annotated[str, Field(min_length=1, max_length=255)]
    offer_source_id: Annotated[str, Field(min_length=1, max_length=255)]
    offer_type: Literal["direct_fulfillment", "replenishment"]
    is_active: Annotated[bool, Field(strict=True)]
    supplier_sku: Annotated[str | None, Field(max_length=120)]
    lead_time_days: Annotated[int | None, Field(strict=True, ge=0)]

    @field_validator("variant_source_id", "offer_source_id")
    @classmethod
    def validate_external_ids(cls, value: str) -> str:
        if value != value.strip():
            raise ValueError("O identificador externo não pode ter espaços externos.")
        return value

    @field_validator("supplier_sku")
    @classmethod
    def validate_supplier_sku(cls, value: str | None) -> str | None:
        if value is not None and (
            not value.strip() or value != value.strip()
        ):
            raise ValueError(
                "O SKU do fornecedor não pode ficar vazio "
                "ou ter espaços externos."
            )
        return value


class ProductSupplierRelationshipSyncPayload(IntegrationPayload):
    source_id: Annotated[str, Field(min_length=1, max_length=255)]
    supplier: SupplierReferencePayload
    is_active: Annotated[bool, Field(strict=True)]
    variant_offers: list[ProductVariantOfferSyncPayload]

    @field_validator("source_id")
    @classmethod
    def validate_source_id(cls, value: str) -> str:
        if value != value.strip():
            raise ValueError("O identificador externo não pode ter espaços externos.")
        return value

    @model_validator(mode="after")
    def validate_offer_ids(self):
        offer_ids = [offer.offer_source_id for offer in self.variant_offers]
        if len(offer_ids) != len(set(offer_ids)):
            raise ValueError("O vínculo contém offer_source_id duplicado.")

        if not self.is_active and any(offer.is_active for offer in self.variant_offers):
            raise ValueError("Vínculo inativo não pode conter ofertas ativas.")

        return self


class ProductImageSyncPayload(IntegrationPayload):
    source_id: Annotated[str, Field(min_length=1, max_length=255)]
    storage_key: Annotated[str, Field(min_length=1, max_length=512)]
    alt_text: Annotated[str, Field(min_length=1, max_length=255)]
    sort_order: Annotated[int, Field(strict=True, ge=0)]
    is_primary: Annotated[bool, Field(strict=True)]
    media_type: Literal["image/webp"]
    size_bytes: Annotated[int, Field(strict=True, gt=0, le=10 * 1024 * 1024)]
    sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]

    @field_validator("source_id", "storage_key")
    @classmethod
    def validate_identifiers(cls, value: str) -> str:
        if value != value.strip():
            raise ValueError("Identificador contém espaços externos.")
        return value

    @field_validator("alt_text")
    @classmethod
    def validate_alt_text(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("O texto alternativo da imagem é obrigatório.")
        return normalized


class ProductSnapshotPayload(IntegrationPayload):
    name: Annotated[str, Field(min_length=1, max_length=180)]
    short_description: Annotated[str | None, Field(max_length=280)]
    description: str | None
    brand: CategoryParentReference
    category: CategoryParentReference
    supplier_relationships: list[ProductSupplierRelationshipSyncPayload]
    variants: list[ProductVariantSyncPayload]
    images: list[ProductImageSyncPayload]

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("O nome do produto não pode ficar vazio.")
        return value

    @model_validator(mode="after")
    def validate_unique_images(self):
        source_ids = [image.source_id for image in self.images]
        sort_orders = [image.sort_order for image in self.images]
        primary_count = sum(image.is_primary for image in self.images)

        if len(source_ids) != len(set(source_ids)):
            raise ValueError("O snapshot contém imagens duplicadas.")

        if len(sort_orders) != len(set(sort_orders)):
            raise ValueError("As posições das imagens devem ser únicas.")

        if primary_count > 1:
            raise ValueError("O produto pode ter apenas uma imagem principal.")

        return self

    @model_validator(mode="after")
    def validate_unique_variants(self):
        source_ids: set[str] = set()
        skus: set[str] = set()
        combinations: set[tuple[str, Decimal, str]] = set()

        for variant in self.variants:
            if variant.source_id in source_ids:
                raise ValueError("O snapshot contém source_id de variante duplicado.")
            if variant.sku in skus:
                raise ValueError("O snapshot contém SKU duplicado.")

            combination = (
                variant.size.system,
                Decimal(variant.size.value),
                variant.color,
            )
            if combination in combinations:
                raise ValueError(
                    "O snapshot contém variantes com tamanho e cor duplicados."
                )

            source_ids.add(variant.source_id)
            skus.add(variant.sku)
            combinations.add(combination)

        return self

    @model_validator(mode="after")
    def validate_supplier_relationships(self):
        variant_by_id = {
            variant.source_id: variant for variant in self.variants
        }

        relationship_ids: set[str] = set()
        supplier_ids: set[str] = set()
        offer_ids: set[str] = set()
        active_direct_variants: set[str] = set()

        for relationship in self.supplier_relationships:
            if relationship.source_id in relationship_ids:
                raise ValueError("O snapshot contém vínculo externo duplicado.")

            if relationship.supplier.source_id in supplier_ids:
                raise ValueError(
                    "O mesmo fornecedor não pode aparecer em vínculos duplicados."
                )

            relationship_ids.add(relationship.source_id)
            supplier_ids.add(relationship.supplier.source_id)

            for offer in relationship.variant_offers:
                if offer.offer_source_id in offer_ids:
                    raise ValueError("O snapshot contém offer_source_id duplicado.")

                offer_ids.add(offer.offer_source_id)

                variant = variant_by_id.get(offer.variant_source_id)
                if variant is None:
                    raise ValueError(
                        "A oferta referencia uma variante ausente do snapshot."
                    )

                if offer.is_active and not relationship.is_active:
                    raise ValueError(
                        "Oferta ativa não pode pertencer a vínculo inativo."
                    )

                if offer.is_active and not variant.is_active:
                    raise ValueError(
                        "Oferta ativa não pode pertencer a variante inativa."
                    )

                if offer.is_active:
                    if offer.offer_type == "direct_fulfillment":
                        if variant.fulfillment_mode != "SUPPLIER_DIRECT":
                            raise ValueError(
                                "direct_fulfillment exige variante SUPPLIER_DIRECT."
                            )

                        if relationship.is_active:
                            active_direct_variants.add(variant.source_id)

                    elif variant.fulfillment_mode != "OWN_STOCK":
                        raise ValueError(
                            "replenishment exige variante OWN_STOCK."
                        )

        for variant in self.variants:
            if (
                variant.is_active
                and variant.fulfillment_mode == "SUPPLIER_DIRECT"
                and variant.source_id not in active_direct_variants
            ):
                raise ValueError(
                    "Variante SUPPLIER_DIRECT ativa exige oferta "
                    "direct_fulfillment ativa."
                )

        return self


class ProductSourcePayload(IntegrationPayload):
    product_id: Annotated[str, Field(min_length=1, max_length=255)]
    revision: Annotated[int, Field(strict=True, ge=1)]
    updated_at: datetime

    @field_validator("product_id")
    @classmethod
    def validate_product_id(cls, value: str) -> str:
        if value != value.strip():
            raise ValueError("O identificador do produto contém espaços externos.")
        return value

    @field_validator("updated_at")
    @classmethod
    def validate_updated_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("updated_at deve incluir informação de fuso horário.")
        return value


class ProductSyncPayload(IntegrationPayload):
    schema_version: Literal["1.0"]
    snapshot_hash_version: Literal["khoda-product-snapshot-v1"]
    operation: Literal["catalog_sync"]
    product_sequence: Annotated[int, Field(strict=True, ge=1)]
    snapshot_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    source: ProductSourcePayload
    product: ProductSnapshotPayload
