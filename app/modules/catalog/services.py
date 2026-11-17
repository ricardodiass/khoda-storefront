import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.modules.catalog.models import Product
from app.modules.supplier_compliance.models import (
    ComplianceReview,
    ProductSupplier,
    ProductVariantOffer,
    Supplier,
)


class ProductPublicationError(ValueError):
    pass


def normalize_datetime(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)

    return value.astimezone(UTC)


def _review_matches_product_snapshot(review, product: Product) -> bool:
    identities = getattr(product, "external_identities", [])

    # Produtos locais sem identidade externa mantêm a regra anterior.
    if not identities:
        return True

    current_hashes = {identity.snapshot_sha256 for identity in identities}

    # Todas as origens externas precisam representar o mesmo snapshot.
    return (
        len(current_hashes) == 1
        and None not in current_hashes
        and review.product_snapshot_sha256 in current_hashes
    )


def publish_product(
    database: Session,
    product_id: uuid.UUID,
    now: datetime | None = None,
) -> Product:
    current_time = normalize_datetime(now or datetime.now(UTC))

    product = database.scalar(
        select(Product)
        .where(Product.id == product_id)
        .options(
            selectinload(Product.external_identities),
            selectinload(Product.variants),
        )
        .with_for_update()
    )

    if product is None:
        raise ProductPublicationError("Produto não encontrado.")

    if product.status not in {"draft", "under_review"}:
        raise ProductPublicationError(
            "Somente produtos em rascunho ou em análise podem ser publicados."
        )

    statement = (
        select(ProductSupplier)
        .join(ProductSupplier.supplier)
        .where(
            ProductSupplier.product_id == product_id,
            ProductSupplier.is_active.is_(True),
            Supplier.status == "approved",
        )
        .options(
            selectinload(ProductSupplier.reviews).selectinload(
                ComplianceReview.evidences
            )
        )
    )

    origins = database.scalars(statement).unique().all()

    eligible_origin_ids = set()

    for origin in origins:
        for review in origin.reviews:
            if review.status != "approved":
                continue

            if review.reviewed_by_user_id is None or review.decided_at is None:
                continue

            if (
                review.valid_until is not None
                and normalize_datetime(review.valid_until) < current_time
            ):
                continue

            if not _review_matches_product_snapshot(review, product):
                continue

            evidences = review.evidences

            if not evidences:
                continue

            if not all(
                evidence.verification_status == "verified"
                and evidence.verified_by_user_id is not None
                and evidence.verified_at is not None
                for evidence in evidences
            ):
                continue

            eligible_origin_ids.add(origin.id)
            break

    if not eligible_origin_ids:
        raise ProductPublicationError(
            "Produto sem origem comercial elegível. "
            "É necessário fornecedor aprovado, avaliação válida "
            "e pelo menos uma evidência verificada."
        )

    direct_variants = [
        variant
        for variant in product.variants
        if variant.is_active
        and variant.fulfillment_mode == "SUPPLIER_DIRECT"
    ]

    if direct_variants:
        direct_variant_ids = {
            variant.id for variant in direct_variants
        }

        offered_variant_ids = set(
            database.scalars(
                select(ProductVariantOffer.variant_id).where(
                    ProductVariantOffer.product_id == product_id,
                    ProductVariantOffer.variant_id.in_(direct_variant_ids),
                    ProductVariantOffer.product_supplier_id.in_(
                        eligible_origin_ids
                    ),
                    ProductVariantOffer.offer_type == "direct_fulfillment",
                    ProductVariantOffer.is_active.is_(True),
                )
            ).all()
        )

        missing_variants = direct_variant_ids - offered_variant_ids

        if missing_variants:
            raise ProductPublicationError(
                "Existem variantes de atendimento direto sem oferta "
                "direct_fulfillment ativa vinculada a fornecedor aprovado "
                "e com conformidade válida."
            )

    product.status = "published"
    product.published_at = current_time

    database.flush()

    return product
