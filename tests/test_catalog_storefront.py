from unittest.mock import MagicMock

import pytest
from sqlalchemy.dialects import postgresql

from app.modules.catalog.storefront import list_public_products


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
