from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import exists, func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.modules.catalog.models import (
    Brand,
    Category,
    Product,
    ProductExternalIdentity,
    ProductVariant,
)
from app.modules.supplier_compliance.models import (
    ComplianceEvidence,
    ComplianceReview,
    ProductSupplier,
    ProductVariantOffer,
    Supplier,
)


def _review_matches_current_snapshot():
    mismatched_identity = exists(
        select(ProductExternalIdentity.id)
        .where(
            ProductExternalIdentity.product_id == Product.id,
            or_(
                ProductExternalIdentity.snapshot_sha256.is_(None),
                ProductExternalIdentity.snapshot_sha256
                != ComplianceReview.product_snapshot_sha256,
                ComplianceReview.product_snapshot_sha256.is_(None),
            ),
        )
        .correlate(Product, ComplianceReview)
    )

    # Sem identidade externa, o produto segue a regra local existente.
    return ~mismatched_identity


def _has_valid_review_for_supplier(current_time: datetime):
    has_evidence = exists(
        select(ComplianceEvidence.id).where(
            ComplianceEvidence.compliance_review_id == ComplianceReview.id
        )
    )

    has_unverified_evidence = exists(
        select(ComplianceEvidence.id).where(
            ComplianceEvidence.compliance_review_id == ComplianceReview.id,
            or_(
                ComplianceEvidence.verification_status != "verified",
                ComplianceEvidence.verified_by_user_id.is_(None),
                ComplianceEvidence.verified_at.is_(None),
            ),
        )
    )

    return exists(
        select(ComplianceReview.id)
        .where(
            ComplianceReview.product_supplier_id == ProductSupplier.id,
            ComplianceReview.status == "approved",
            ComplianceReview.reviewed_by_user_id.is_not(None),
            ComplianceReview.decided_at.is_not(None),
            _review_matches_current_snapshot(),
            or_(
                ComplianceReview.valid_until.is_(None),
                ComplianceReview.valid_until >= current_time,
            ),
            has_evidence,
            ~has_unverified_evidence,
        )
        .correlate(ProductSupplier, Product)
    )


def _has_eligible_direct_offer_for_variant(current_time: datetime):
    statement = (
        select(ProductVariantOffer.id)
        .join(
            ProductSupplier,
            ProductSupplier.id == ProductVariantOffer.product_supplier_id,
        )
        .join(
            Supplier,
            Supplier.id == ProductSupplier.supplier_id,
        )
        .where(
            ProductVariantOffer.product_id == Product.id,
            ProductVariantOffer.variant_id == ProductVariant.id,
            ProductVariantOffer.offer_type == "direct_fulfillment",
            ProductVariantOffer.is_active.is_(True),
            ProductSupplier.product_id == Product.id,
            ProductSupplier.is_active.is_(True),
            Supplier.status == "approved",
            _has_valid_review_for_supplier(current_time),
        )
        .correlate(Product, ProductVariant)
    )

    return exists(statement)


def _has_direct_variant_without_eligible_offer(current_time: datetime):
    return exists(
        select(ProductVariant.id).where(
            ProductVariant.product_id == Product.id,
            ProductVariant.is_active.is_(True),
            ProductVariant.fulfillment_mode == "SUPPLIER_DIRECT",
            ~_has_eligible_direct_offer_for_variant(current_time),
        )
    )


def list_active_categories(database: Session) -> list[Category]:
    statement = (
        select(Category).where(Category.is_active.is_(True)).order_by(Category.name)
    )

    return list(database.scalars(statement).all())


def list_public_products(
    database: Session,
    category_slug: str | None = None,
    search: str | None = None,
    sort_by: str = "recentes",
) -> list[tuple[Product, Decimal]]:
    current_time = datetime.now(UTC)

    has_valid_review = _has_valid_review_for_supplier(current_time)

    has_approved_supplier = exists(
        select(ProductSupplier.id)
        .join(Supplier, Supplier.id == ProductSupplier.supplier_id)
        .where(
            ProductSupplier.product_id == Product.id,
            ProductSupplier.is_active.is_(True),
            Supplier.status == "approved",
            has_valid_review,
        )
    )

    has_active_variant = exists(
        select(ProductVariant.id).where(
            ProductVariant.product_id == Product.id,
            ProductVariant.is_active.is_(True),
        )
    )

    has_direct_variant_without_offer = (
        _has_direct_variant_without_eligible_offer(current_time)
    )

    starting_price = (
        select(func.min(ProductVariant.price))
        .where(
            ProductVariant.product_id == Product.id,
            ProductVariant.is_active.is_(True),
        )
        .scalar_subquery()
    )

    statement = (
        select(Product, starting_price.label("starting_price"))
        .join(Product.brand)
        .join(Product.category)
        .options(
            selectinload(Product.brand),
            selectinload(Product.category),
            selectinload(Product.images),
        )
        .where(
            Product.status == "published",
            Brand.is_active.is_(True),
            Category.is_active.is_(True),
            has_approved_supplier,
            has_active_variant,
            ~has_direct_variant_without_offer,
        )
    )

    ordering_options = {
        "recentes": (Product.published_at.desc(), Product.name.asc()),
        "nome": (Product.name.asc(),),
        "menor_preco": (starting_price.asc(), Product.name.asc()),
        "maior_preco": (starting_price.desc(), Product.name.asc()),
    }

    statement = statement.order_by(
        *ordering_options.get(sort_by, ordering_options["recentes"])
    )

    if category_slug:
        statement = statement.where(Category.slug == category_slug)

    if search and search.strip():
        pattern = f"%{search.strip()}%"
        statement = statement.where(
            or_(
                Product.name.ilike(pattern),
                Brand.name.ilike(pattern),
                Product.short_description.ilike(pattern),
            )
        )

    rows = database.execute(statement).all()

    return [(row[0], row[1]) for row in rows]


def get_public_product(
    database: Session,
    slug: str,
) -> tuple[Product, list[ProductVariant]] | None:
    current_time = datetime.now(UTC)

    has_valid_review = _has_valid_review_for_supplier(current_time)

    has_approved_supplier = exists(
        select(ProductSupplier.id)
        .join(Supplier, Supplier.id == ProductSupplier.supplier_id)
        .where(
            ProductSupplier.product_id == Product.id,
            ProductSupplier.is_active.is_(True),
            Supplier.status == "approved",
            has_valid_review,
        )
    )

    has_direct_variant_without_offer = (
        _has_direct_variant_without_eligible_offer(current_time)
    )

    statement = (
        select(Product)
        .join(Product.brand)
        .join(Product.category)
        .options(
            selectinload(Product.brand),
            selectinload(Product.category),
            selectinload(Product.variants),
            selectinload(Product.images),
        )
        .where(
            Product.slug == slug,
            Product.status == "published",
            Brand.is_active.is_(True),
            Category.is_active.is_(True),
            has_approved_supplier,
            ~has_direct_variant_without_offer,
        )
    )

    product = database.scalar(statement)

    if product is None:
        return None

    active_variants = sorted(
        (variant for variant in product.variants if variant.is_active),
        key=lambda variant: (
            variant.size_system,
            variant.size_value,
            variant.color,
        ),
    )

    if not active_variants:
        return None

    return product, active_variants
