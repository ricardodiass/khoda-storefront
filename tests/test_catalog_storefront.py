from unittest.mock import MagicMock

import pytest
from sqlalchemy.dialects import postgresql

from app.modules.catalog.storefront import get_public_product, list_public_products


def assert_direct_offer_guard(statement):
    sql = " ".join(
        str(
            statement.compile(
                dialect=postgresql.dialect(),
                compile_kwargs={"literal_binds": True},
            )
        ).lower().split()
    )

    required_conditions = (
        "product_variant_offers",
        "product_variant_offers.offer_type = 'direct_fulfillment'",
        "product_variant_offers.is_active is true",
        "product_variants.fulfillment_mode = 'supplier_direct'",
        "product_variants.is_active is true",
        "product_suppliers.is_active is true",
        "suppliers.status = 'approved'",
    )

    for condition in required_conditions:
        assert condition in sql, (
            f"Consulta pública não aplica a condição: {condition}"
        )


@pytest.mark.parametrize(
    ("sort_by", "expected_order"),
    [
        ("recentes", ["products.published_at desc", "products.name asc"]),
        ("nome", ["products.name asc"]),
        ("menor_preco", ["price", "products.name asc"]),
        ("maior_preco", ["price", "products.name asc"]),
        ("invalido", ["products.published_at desc", "products.name asc"]),
    ],
)
def test_public_products_uses_expected_ordering(sort_by, expected_order):
    database = MagicMock()
    database.execute.return_value.all.return_value = []

    list_public_products(database, sort_by=sort_by)

    statement = database.execute.call_args.args[0]
    ordering = [
        " ".join(str(clause.compile(dialect=postgresql.dialect())).lower().split())
        for clause in statement._order_by_clauses
    ]

    assert len(ordering) == len(expected_order)

    for actual, expected in zip(ordering, expected_order, strict=True):
        assert expected in actual

    if sort_by in {"menor_preco", "maior_preco"}:
        direction = "asc" if sort_by == "menor_preco" else "desc"
        assert "select min(product_variants.price)" in ordering[0]
        assert ordering[0].endswith(direction)



def test_public_product_listing_requires_current_snapshot_review():
    database = MagicMock()
    database.execute.return_value.all.return_value = []

    list_public_products(database)

    sql = str(
        database.execute.call_args.args[0].compile(
            dialect=postgresql.dialect()
        )
    ).lower()

    assert "product_external_identities.snapshot_sha256" in sql
    assert "compliance_reviews.product_snapshot_sha256" in sql
    assert_direct_offer_guard(database.execute.call_args.args[0])


def test_public_product_detail_requires_current_snapshot_review():
    database = MagicMock()
    database.scalar.return_value = None

    result = get_public_product(database, "tenis-exemplo")

    sql = str(
        database.scalar.call_args.args[0].compile(
            dialect=postgresql.dialect()
        )
    ).lower()

    assert result is None
    assert "product_external_identities.snapshot_sha256" in sql
    assert "compliance_reviews.product_snapshot_sha256" in sql
    assert_direct_offer_guard(database.scalar.call_args.args[0])
