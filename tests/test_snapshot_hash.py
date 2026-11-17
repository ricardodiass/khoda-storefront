import hashlib
from decimal import Decimal

import pytest

from app.modules.catalog.snapshot_hash import (
    CANONICALIZATION_VERSION,
    canonical_product_snapshot_bytes,
    hash_product_snapshot,
)


def test_snapshot_uses_canonical_json_and_stable_sha256():
    product = {
        "variants": [
            {"source_id": "variant-1", "size": {"value": "38", "system": "BR"}},
            {"source_id": "variant-2", "size": {"value": "39", "system": "BR"}},
        ],
        "price": {"currency": "BRL", "amount": "299.90"},
        "name": "Tênis",
    }
    expected = (
        '{"name":"Tênis","price":{"amount":"299.90","currency":"BRL"},'
        '"variants":[{"size":{"system":"BR","value":"38"},'
        '"source_id":"variant-1"},{"size":{"system":"BR","value":"39"},'
        '"source_id":"variant-2"}]}'
    ).encode()

    assert CANONICALIZATION_VERSION == "khoda-product-snapshot-v1"
    assert canonical_product_snapshot_bytes(product) == expected
    assert hash_product_snapshot(product) == hashlib.sha256(expected).hexdigest()


def test_object_key_order_does_not_change_hash():
    first = {"name": "Tênis", "active": True}
    second = {"active": True, "name": "Tênis"}

    assert hash_product_snapshot(first) == hash_product_snapshot(second)


def test_array_order_changes_hash():
    first = {"variants": [{"source_id": "a"}, {"source_id": "b"}]}
    second = {"variants": [{"source_id": "b"}, {"source_id": "a"}]}

    assert hash_product_snapshot(first) != hash_product_snapshot(second)


@pytest.mark.parametrize(
    "value",
    [
        {"price": 12.5},
        {"nested": {"amount": Decimal("12.50")}},
        {"invalid": (1, 2)},
        {1: "invalid-key"},
    ],
)
def test_noncanonical_types_are_rejected(value):
    with pytest.raises(ValueError):
        canonical_product_snapshot_bytes(value)


def test_root_must_be_json_object():
    with pytest.raises(ValueError):
        canonical_product_snapshot_bytes(["not", "an", "object"])
