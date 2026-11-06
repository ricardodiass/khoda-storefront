import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.modules.catalog.models import Product
from app.modules.supplier_compliance.models import (
    ComplianceReview,
    ProductSupplier,
    Supplier,
)


class ProductPublicationError(ValueError):
    pass


def normalize_datetime(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)

    return value.astimezone(UTC)


def publish_product(
    database: Session,
    product_id: uuid.UUID,
    now: datetime | None = None,
) -> Product:
    current_time = normalize_datetime(now or datetime.now(UTC))

    product = database.scalar(
        select(Product).where(Product.id == product_id).with_for_update()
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

            product.status = "published"
            product.published_at = current_time

            database.flush()

            return product

    raise ProductPublicationError(
        "Produto sem origem comercial elegível. "
        "É necessário fornecedor aprovado, avaliação válida "
        "e pelo menos uma evidência verificada."
    )
