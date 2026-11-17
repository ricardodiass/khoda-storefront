from __future__ import annotations

import re
import unicodedata
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.catalog.integration_product_schemas import ProductSyncPayload
from app.modules.catalog.integration_supplier_sync import sync_supplier_relationships
from app.modules.catalog.integration_sync import CatalogSyncError, select_record
from app.modules.catalog.models import (
    Brand,
    BrandExternalIdentity,
    Category,
    CategoryExternalIdentity,
    Product,
    ProductExternalIdentity,
    ProductVariant,
    ProductVariantExternalIdentity,
)
from app.modules.catalog.snapshot_hash import hash_product_snapshot
from app.modules.integration_auth.models import IntegrationClient
from app.modules.integration_auth.operation_services import (
    claim_idempotency_record,
    complete_idempotency_record,
    reserve_sequence,
)


def generate_product_slug(name: str) -> str:
    normalized = unicodedata.normalize("NFKD", name)
    ascii_name = normalized.encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_name.lower())
    slug = slug.strip("-")[:200].rstrip("-")

    if not slug:
        raise CatalogSyncError(
            "invalid_product_slug",
            "Não foi possível gerar um slug válido para o produto.",
            "name",
        )

    return slug


def _resolve_references(
    session: Session,
    client: IntegrationClient,
    payload: ProductSyncPayload,
) -> tuple[Brand, Category]:
    brand_identity = session.scalar(
        select(BrandExternalIdentity).where(
            BrandExternalIdentity.source_system == client.code,
            BrandExternalIdentity.source_id == payload.product.brand.source_id,
        )
    )
    if brand_identity is None:
        raise CatalogSyncError(
            "external_brand_not_mapped",
            "A marca ainda não foi sincronizada para esta origem.",
            "product.brand.source_id",
        )

    category_identity = session.scalar(
        select(CategoryExternalIdentity).where(
            CategoryExternalIdentity.source_system == client.code,
            CategoryExternalIdentity.source_id == payload.product.category.source_id,
        )
    )
    if category_identity is None:
        raise CatalogSyncError(
            "external_category_not_mapped",
            "A categoria ainda não foi sincronizada para esta origem.",
            "product.category.source_id",
        )

    brand = session.get(Brand, brand_identity.brand_id)
    category = session.get(Category, category_identity.category_id)

    if brand is None or category is None:
        raise RuntimeError("Uma identidade externa aponta para registro inexistente.")

    if not brand.is_active:
        raise CatalogSyncError(
            "inactive_product_brand",
            "Não é possível sincronizar produto com marca inativa.",
            "product.brand.source_id",
        )

    if not category.is_active:
        raise CatalogSyncError(
            "inactive_product_category",
            "Não é possível sincronizar produto com categoria inativa.",
            "product.category.source_id",
        )

    return brand, category


def _validate_snapshot_capabilities(payload: ProductSyncPayload) -> None:
    if payload.product.images:
        raise CatalogSyncError(
            "product_images_not_supported",
            "A transferência e persistência de imagens ainda não estão implementadas.",
            "product.images",
        )


def _validate_revision(
    identity: ProductExternalIdentity,
    *,
    revision: int,
    snapshot_hash: str,
) -> bool:
    if revision < identity.source_revision:
        raise CatalogSyncError(
            "stale_product_revision",
            "A revisão recebida é anterior à última revisão aplicada.",
            "source.revision",
        )

    if revision == identity.source_revision:
        if snapshot_hash != identity.snapshot_sha256:
            raise CatalogSyncError(
                "product_revision_conflict",
                "A mesma revisão já foi aplicada com conteúdo diferente.",
                "snapshot_sha256",
            )
        return False

    if snapshot_hash == identity.snapshot_sha256:
        raise CatalogSyncError(
            "product_revision_without_change",
            "Uma nova revisão exige alteração no conteúdo comercial.",
            "source.revision",
        )

    return True


def _validate_variant_uniqueness(
    session: Session,
    product: Product,
    item,
    variant: ProductVariant | None,
) -> None:
    sku_query = select(ProductVariant.id).where(
        ProductVariant.sku == item.sku
    )
    combination_query = select(ProductVariant.id).where(
        ProductVariant.product_id == product.id,
        ProductVariant.size_system == item.size.system,
        ProductVariant.size_value == Decimal(item.size.value),
        ProductVariant.color == item.color,
    )

    if variant is not None:
        sku_query = sku_query.where(ProductVariant.id != variant.id)
        combination_query = combination_query.where(
            ProductVariant.id != variant.id
        )

    if session.scalar(sku_query) is not None:
        raise CatalogSyncError(
            "variant_sku_conflict",
            "O SKU informado já pertence a outra variante.",
            "product.variants.sku",
        )

    if session.scalar(combination_query) is not None:
        raise CatalogSyncError(
            "variant_combination_conflict",
            "Já existe uma variante com o mesmo tamanho e cor neste produto.",
            "product.variants",
        )


def _sync_variants(
    session: Session,
    client: IntegrationClient,
    product: Product,
    payload: ProductSyncPayload,
) -> None:
    incoming_ids = {item.source_id for item in payload.product.variants}

    existing_identities = session.scalars(
        select(ProductVariantExternalIdentity)
        .join(
            ProductVariant,
            ProductVariant.id == ProductVariantExternalIdentity.variant_id,
        )
        .where(
            ProductVariantExternalIdentity.source_system == client.code,
            ProductVariant.product_id == product.id,
        )
        .with_for_update()
    ).all()

    missing_ids = {
        identity.source_id for identity in existing_identities
    } - incoming_ids

    if missing_ids:
        raise CatalogSyncError(
            "variant_removal_requires_explicit_deactivation",
            (
                "O snapshot omitiu variantes já sincronizadas. "
                "Mantenha-as no snapshot e envie is_active=false para desativá-las."
            ),
            "product.variants",
        )

    for item in payload.product.variants:
        identity = session.scalar(
            select(ProductVariantExternalIdentity)
            .where(
                ProductVariantExternalIdentity.source_system == client.code,
                ProductVariantExternalIdentity.source_id == item.source_id,
            )
            .with_for_update()
        )

        variant = None
        if identity is not None:
            variant = session.get(ProductVariant, identity.variant_id)

            if variant is None:
                raise RuntimeError(
                    "A identidade externa aponta para variante inexistente."
                )

            if variant.product_id != product.id:
                raise CatalogSyncError(
                    "external_variant_identity_conflict",
                    "A identidade externa da variante pertence a outro produto.",
                    "product.variants.source_id",
                )

        _validate_variant_uniqueness(session, product, item, variant)

        values = {
            "sku": item.sku,
            "size_system": item.size.system,
            "size_value": Decimal(item.size.value),
            "color": item.color,
            "fulfillment_mode": item.fulfillment_mode,
            "price": Decimal(item.price.amount),
            "compare_at_price": (
                Decimal(item.compare_at_price.amount)
                if item.compare_at_price is not None
                else None
            ),
            "currency": item.price.currency,
            "is_active": item.is_active,
        }

        if variant is None:
            variant = ProductVariant(
                product_id=product.id,
                **values,
            )
            session.add(variant)
            session.flush()

            session.add(
                ProductVariantExternalIdentity(
                    variant_id=variant.id,
                    source_system=client.code,
                    source_id=item.source_id,
                )
            )
        else:
            for field, value in values.items():
                setattr(variant, field, value)

        session.flush()


def sync_product(
    session: Session,
    client: IntegrationClient,
    source_id: str,
    payload: ProductSyncPayload,
    idempotency_key: str,
) -> tuple[int, dict]:
    try:
        if not source_id or source_id != source_id.strip():
            raise CatalogSyncError(
                "invalid_source_id",
                "O identificador externo do produto é inválido.",
                "source_product_id",
            )

        if payload.source.product_id != source_id:
            raise CatalogSyncError(
                "product_source_id_mismatch",
                "source.product_id deve corresponder ao identificador da rota.",
                "source.product_id",
            )

        claim = claim_idempotency_record(
            session,
            client,
            key=idempotency_key,
            method="PUT",
            path=f"/api/integrations/v1/products/{source_id}",
            payload=payload.model_dump(mode="json"),
        )

        if claim.replay:
            return (
                claim.record.response_status or 200,
                claim.record.response_body or {},
            )

        reserve_sequence(
            session,
            client,
            entity_type="product",
            source_id=source_id,
            sequence_number=payload.product_sequence,
            asynchronous=False,
        )

        _validate_snapshot_capabilities(payload)

        product_snapshot = payload.product.model_dump(mode="json")
        calculated_hash = hash_product_snapshot(product_snapshot)

        if calculated_hash != payload.snapshot_sha256:
            raise CatalogSyncError(
                "snapshot_hash_mismatch",
                "O SHA-256 informado não corresponde ao conteúdo do produto.",
                "snapshot_sha256",
            )

        brand, category = _resolve_references(session, client, payload)

        identity = session.scalar(
            select(ProductExternalIdentity)
            .where(
                ProductExternalIdentity.source_system == client.code,
                ProductExternalIdentity.source_id == source_id,
            )
            .with_for_update()
        )

        created = identity is None
        changed = True

        if created:
            slug = generate_product_slug(payload.product.name)

            slug_owner = session.scalar(
                select(Product.id).where(Product.slug == slug)
            )
            if slug_owner is not None:
                raise CatalogSyncError(
                    "product_slug_conflict",
                    "O slug gerado já pertence a outro produto.",
                    "product.name",
                )

            product = Product(
                brand_id=brand.id,
                category_id=category.id,
                name=payload.product.name,
                slug=slug,
                short_description=payload.product.short_description,
                description=payload.product.description,
                status="draft",
            )
            session.add(product)
            session.flush()

            identity = ProductExternalIdentity(
                product_id=product.id,
                source_system=client.code,
                source_id=source_id,
                source_revision=payload.source.revision,
                snapshot_sha256=calculated_hash,
                source_updated_at=payload.source.updated_at,
            )
            session.add(identity)
            session.flush()
        else:
            product = session.get(Product, identity.product_id)

            if product is None:
                raise RuntimeError(
                    "A identidade externa aponta para produto inexistente."
                )

            changed = _validate_revision(
                identity,
                revision=payload.source.revision,
                snapshot_hash=calculated_hash,
            )

            if changed:
                product.brand_id = brand.id
                product.category_id = category.id
                product.name = payload.product.name
                product.short_description = payload.product.short_description
                product.description = payload.product.description

                if product.status == "published":
                    product.status = "under_review"

                identity.source_revision = payload.source.revision
                identity.snapshot_sha256 = calculated_hash
                identity.source_updated_at = payload.source.updated_at

        if created or changed:
            _sync_variants(session, client, product, payload)
            sync_supplier_relationships(
                session,
                client,
                product,
                payload,
            )

        response = {
            "source": {
                "product_id": source_id,
                "revision": payload.source.revision,
            },
            "storefront": {
                "product_id": str(product.id),
                "slug": product.slug,
                "catalog_status": product.status,
            },
            "result": "synced",
            "sequence": {
                "received": payload.product_sequence,
                "completed": payload.product_sequence,
            },
            "publication": {"status": "not_requested"},
            "received_at": datetime.now(UTC).isoformat(),
        }

        record = session.scalar(
            select_record(client.id, idempotency_key)
        )
        complete_idempotency_record(
            record,
            response_status=201 if created else 200,
            response_body=response,
        )
        session.commit()

        return (201 if created else 200), response

    except Exception:
        session.rollback()
        raise
