from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.database import Base
from app.modules.authentication.models import User
from app.modules.catalog.models import (
    Brand,
    Category,
    Product,
    ProductVariant,
)
from app.modules.catalog.storefront import (
    get_public_product,
    list_public_products,
)
from app.modules.supplier_compliance.models import (
    ComplianceEvidence,
    ComplianceReview,
    ProductSupplier,
    ProductVariantOffer,
    Supplier,
)

REQUIRED_TABLES = {
    "users",
    "integration_clients",
    "brands",
    "categories",
    "products",
    "product_variants",
    "product_external_identities",
    "product_images",
    "suppliers",
    "supplier_documents",
    "product_suppliers",
    "compliance_reviews",
    "compliance_evidences",
    "product_variant_offers",
}


@pytest.fixture
def database():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    def configure_sqlite(connection, _):
        connection.execute("PRAGMA foreign_keys=ON")

    event.listen(engine, "connect", configure_sqlite)

    tables = [
        table
        for table in Base.metadata.sorted_tables
        if table.name in REQUIRED_TABLES
    ]
    Base.metadata.create_all(engine, tables=tables)

    with Session(engine) as session:
        yield session

    engine.dispose()


def create_public_product(
    database,
    *,
    fulfillment_modes=("SUPPLIER_DIRECT",),
    offer_indexes=(0,),
    offer_type="direct_fulfillment",
    offer_active=True,
    supplier_status="approved",
    link_active=True,
    review_status="approved",
    evidence_status="verified",
    valid_until=None,
):
    now = datetime.now(UTC)

    user = User(
        full_name="Usuário de Teste",
        email="catalog-test@example.com",
        password_hash="test-password-hash",
    )

    brand = Brand(
        name="Marca de Teste",
        slug="marca-teste",
    )

    category = Category(
        name="Calçados",
        slug="calcados",
    )

    database.add_all([user, brand, category])
    database.flush()

    supplier = Supplier(
        legal_name="Fornecedor de Teste Ltda.",
        status=supplier_status,
        created_by_user_id=user.id,
    )

    product = Product(
        name="Tênis de Teste",
        slug="tenis-de-teste",
        brand_id=brand.id,
        category_id=category.id,
        status="published",
        published_at=now,
    )

    database.add_all([supplier, product])
    database.flush()

    variants = []

    for index, fulfillment_mode in enumerate(fulfillment_modes):
        variant = ProductVariant(
            product_id=product.id,
            sku=f"SKU-TEST-{index + 1}",
            size_system="BR",
            size_value=Decimal(38 + index),
            color="Preto",
            fulfillment_mode=fulfillment_mode,
            price=Decimal("299.90"),
            is_active=True,
        )
        variants.append(variant)

    database.add_all(variants)
    database.flush()

    link = ProductSupplier(
        product_id=product.id,
        supplier_id=supplier.id,
        is_active=link_active,
        created_by_user_id=user.id,
    )

    database.add(link)
    database.flush()

    reviewed = review_status != "pending"
    decision_time = now

    if valid_until is not None and valid_until < now:
        decision_time = valid_until - timedelta(days=1)

    review = ComplianceReview(
        product_supplier_id=link.id,
        status=review_status,
        reviewed_by_user_id=user.id if reviewed else None,
        decided_at=decision_time if reviewed else None,
        valid_until=valid_until,
    )

    database.add(review)
    database.flush()

    verified = evidence_status in {"verified", "rejected"}

    evidence = ComplianceEvidence(
        compliance_review_id=review.id,
        evidence_type="certification",
        description="Evidência de conformidade para teste.",
        source_reference="https://example.com/evidence.pdf",
        verification_status=evidence_status,
        verified_by_user_id=user.id if verified else None,
        verified_at=now if verified else None,
        uploaded_by_user_id=user.id,
    )

    database.add(evidence)

    for index in offer_indexes:
        offer = ProductVariantOffer(
            product_id=product.id,
            product_supplier_id=link.id,
            variant_id=variants[index].id,
            offer_type=offer_type,
            is_active=offer_active,
        )
        database.add(offer)

    database.flush()

    return product, variants


def assert_public_presence(database, product, expected):
    database.flush()

    listed_products = list_public_products(database)
    listed_ids = {item.id for item, _ in listed_products}

    detail = get_public_product(database, product.slug)

    if expected:
        assert product.id in listed_ids
        assert detail is not None
        assert detail[0].id == product.id
    else:
        assert product.id not in listed_ids
        assert detail is None


def test_own_stock_is_public_without_supplier_offer(database):
    product, _ = create_public_product(
        database,
        fulfillment_modes=("OWN_STOCK",),
        offer_indexes=(),
    )

    assert_public_presence(database, product, expected=True)


def test_direct_variant_is_public_with_eligible_offer(database):
    product, _ = create_public_product(database)

    assert_public_presence(database, product, expected=True)


@pytest.mark.parametrize(
    ("scenario", "overrides"),
    [
        (
            "sem oferta",
            {"offer_indexes": ()},
        ),
        (
            "somente reposição",
            {"offer_type": "replenishment"},
        ),
        (
            "oferta inativa",
            {"offer_active": False},
        ),
        (
            "fornecedor pendente",
            {"supplier_status": "pending_review"},
        ),
        (
            "vínculo inativo",
            {"link_active": False},
        ),
        (
            "avaliação pendente",
            {"review_status": "pending"},
        ),
        (
            "evidência pendente",
            {"evidence_status": "pending"},
        ),
        (
            "avaliação vencida",
            {
                "valid_until": datetime.now(UTC) - timedelta(days=1),
            },
        ),
    ],
)
def test_direct_variant_is_not_public_without_eligible_offer(
    database,
    scenario,
    overrides,
):
    product, _ = create_public_product(database, **overrides)

    assert_public_presence(database, product, expected=False)


def test_every_active_direct_variant_requires_an_offer(database):
    product, _ = create_public_product(
        database,
        fulfillment_modes=(
            "SUPPLIER_DIRECT",
            "SUPPLIER_DIRECT",
        ),
        offer_indexes=(0,),
    )

    assert_public_presence(database, product, expected=False)


def test_inactive_direct_variant_does_not_require_an_offer(database):
    product, variants = create_public_product(
        database,
        fulfillment_modes=(
            "SUPPLIER_DIRECT",
            "OWN_STOCK",
        ),
        offer_indexes=(0,),
    )

    variants[0].is_active = False
    database.flush()

    assert_public_presence(database, product, expected=True)
