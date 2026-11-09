import hashlib
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.modules.cart.services import (
    CART_TTL,
    CartQuantityError,
    _validate_quantity,
    calculate_cart_subtotal,
    create_cart,
    generate_cart_token,
    get_active_cart,
    hash_cart_token,
    normalize_datetime,
)

NOW = datetime(2026, 11, 6, 18, 0, tzinfo=UTC)


def test_generate_cart_token_returns_random_tokens():
    first = generate_cart_token()
    second = generate_cart_token()

    assert len(first) >= 32
    assert first != second


def test_hash_cart_token_uses_sha256():
    token = "test-cart-token"

    result = hash_cart_token(token)

    assert result == hashlib.sha256(token.encode("utf-8")).hexdigest()
    assert len(result) == 64
    assert result != token


def test_hash_cart_token_rejects_empty_value():
    with pytest.raises(ValueError, match="Token do carrinho inválido"):
        hash_cart_token("")


def test_normalize_datetime_assigns_utc_to_naive_datetime():
    value = datetime(2026, 11, 6, 18, 0)

    result = normalize_datetime(value)

    assert result.tzinfo == UTC
    assert result.hour == 18


def test_normalize_datetime_converts_aware_datetime_to_utc():
    value = datetime.fromisoformat("2026-11-06T15:00:00-03:00")

    result = normalize_datetime(value)

    assert result == NOW


def test_create_cart_stores_hash_and_sets_expiration():
    database = MagicMock()
    token = generate_cart_token()

    result = create_cart(database, token, now=NOW)

    database.add.assert_called_once_with(result)
    database.flush.assert_called_once()

    assert result.token_hash == hash_cart_token(token)
    assert result.token_hash != token
    assert result.status == "active"
    assert result.expires_at == NOW + CART_TTL


def test_get_active_cart_returns_none_without_token():
    database = MagicMock()

    result = get_active_cart(database, None, now=NOW)

    assert result is None
    database.scalar.assert_not_called()


def test_get_active_cart_returns_active_cart():
    database = MagicMock()
    cart = SimpleNamespace(
        status="active",
        expires_at=NOW + timedelta(days=5),
    )
    database.scalar.return_value = cart

    result = get_active_cart(database, "valid-token", now=NOW)

    assert result is cart
    database.flush.assert_not_called()


def test_get_active_cart_expires_outdated_cart():
    database = MagicMock()
    cart = SimpleNamespace(
        status="active",
        expires_at=NOW - timedelta(seconds=1),
    )
    database.scalar.return_value = cart

    result = get_active_cart(database, "expired-token", now=NOW)

    assert result is None
    assert cart.status == "expired"
    database.flush.assert_called_once()


def test_get_active_cart_ignores_non_active_cart():
    database = MagicMock()
    cart = SimpleNamespace(
        status="converted",
        expires_at=NOW + timedelta(days=5),
    )
    database.scalar.return_value = cart

    result = get_active_cart(database, "converted-token", now=NOW)

    assert result is None


@pytest.mark.parametrize("quantity", [1, 2, 50, 99])
def test_validate_quantity_accepts_valid_values(quantity):
    _validate_quantity(quantity)


@pytest.mark.parametrize("quantity", [0, -1, 100, True, False, 1.5, "2"])
def test_validate_quantity_rejects_invalid_values(quantity):
    with pytest.raises(CartQuantityError):
        _validate_quantity(quantity)


def test_calculate_cart_subtotal_uses_current_variant_prices():
    items = [
        SimpleNamespace(
            variant=SimpleNamespace(price=Decimal("100.00")),
            quantity=2,
        ),
        SimpleNamespace(
            variant=SimpleNamespace(price=Decimal("49.90")),
            quantity=1,
        ),
    ]

    result = calculate_cart_subtotal(items)

    assert result == Decimal("249.90")


def test_calculate_cart_subtotal_returns_zero_for_empty_cart():
    assert calculate_cart_subtotal([]) == Decimal("0.00")


def _make_service_cart():
    from uuid import uuid4

    return SimpleNamespace(
        id=uuid4(),
        status="active",
        expires_at=NOW + timedelta(days=5),
    )


def _make_service_variant(active=True):
    from uuid import uuid4

    product = SimpleNamespace(slug="produto-teste")

    return SimpleNamespace(
        id=uuid4(),
        is_active=active,
        product=product,
    )


def _allow_public_variant(monkeypatch, variant):
    monkeypatch.setattr(
        "app.modules.cart.services.get_public_product",
        lambda database, slug: (variant.product, [variant]),
    )


def test_add_cart_item_creates_new_line(monkeypatch):
    from app.modules.cart.services import add_cart_item

    database = MagicMock()
    cart = _make_service_cart()
    variant = _make_service_variant()

    database.scalar.side_effect = [cart, variant, None]
    _allow_public_variant(monkeypatch, variant)

    result = add_cart_item(
        database,
        cart.id,
        variant.id,
        quantity=2,
        now=NOW,
    )

    assert result.cart_id == cart.id
    assert result.product_variant_id == variant.id
    assert result.quantity == 2
    database.add.assert_called_once_with(result)
    database.flush.assert_called_once()


def test_add_cart_item_increases_existing_quantity(monkeypatch):
    from app.modules.cart.services import add_cart_item

    database = MagicMock()
    cart = _make_service_cart()
    variant = _make_service_variant()
    existing = SimpleNamespace(quantity=3)

    database.scalar.side_effect = [cart, variant, existing]
    _allow_public_variant(monkeypatch, variant)

    result = add_cart_item(
        database,
        cart.id,
        variant.id,
        quantity=2,
        now=NOW,
    )

    assert result is existing
    assert existing.quantity == 5
    database.add.assert_not_called()
    database.flush.assert_called_once()


def test_add_cart_item_rejects_quantity_above_limit(monkeypatch):
    from app.modules.cart.services import CartQuantityError, add_cart_item

    database = MagicMock()
    cart = _make_service_cart()
    variant = _make_service_variant()
    existing = SimpleNamespace(quantity=98)

    database.scalar.side_effect = [cart, variant, existing]
    _allow_public_variant(monkeypatch, variant)

    with pytest.raises(CartQuantityError):
        add_cart_item(
            database,
            cart.id,
            variant.id,
            quantity=2,
            now=NOW,
        )

    assert existing.quantity == 98
    database.flush.assert_not_called()


def test_add_cart_item_rejects_inactive_variant():
    from app.modules.cart.services import (
        CartProductUnavailableError,
        add_cart_item,
    )

    database = MagicMock()
    cart = _make_service_cart()
    variant = _make_service_variant(active=False)

    database.scalar.side_effect = [cart, variant]

    with pytest.raises(CartProductUnavailableError):
        add_cart_item(
            database,
            cart.id,
            variant.id,
            now=NOW,
        )

    database.flush.assert_not_called()


def test_add_cart_item_rejects_product_without_public_approval(monkeypatch):
    from app.modules.cart.services import (
        CartProductUnavailableError,
        add_cart_item,
    )

    database = MagicMock()
    cart = _make_service_cart()
    variant = _make_service_variant()

    database.scalar.side_effect = [cart, variant]

    monkeypatch.setattr(
        "app.modules.cart.services.get_public_product",
        lambda database, slug: None,
    )

    with pytest.raises(CartProductUnavailableError):
        add_cart_item(
            database,
            cart.id,
            variant.id,
            now=NOW,
        )

    database.flush.assert_not_called()


def test_update_cart_item_quantity_changes_quantity(monkeypatch):
    from app.modules.cart import services as cart_services
    from app.modules.cart.services import update_cart_item_quantity

    database = MagicMock()
    cart = _make_service_cart()
    item = SimpleNamespace(
        quantity=2,
        variant=_make_service_variant(),
    )

    database.scalar.side_effect = [cart, item]

    monkeypatch.setattr(
        cart_services,
        "_is_variant_available",
        lambda database, variant: True,
    )

    result = update_cart_item_quantity(
        database,
        cart.id,
        __import__("uuid").uuid4(),
        7,
        now=NOW,
    )

    assert result is item
    assert item.quantity == 7
    database.flush.assert_called_once()


def test_update_cart_item_quantity_rejects_missing_item():
    from app.modules.cart.services import (
        CartItemNotFoundError,
        update_cart_item_quantity,
    )

    database = MagicMock()
    cart = _make_service_cart()
    database.scalar.side_effect = [cart, None]

    with pytest.raises(CartItemNotFoundError):
        update_cart_item_quantity(
            database,
            cart.id,
            __import__("uuid").uuid4(),
            3,
            now=NOW,
        )

    database.flush.assert_not_called()


def test_remove_cart_item_deletes_line():
    from app.modules.cart.services import remove_cart_item

    database = MagicMock()
    cart = _make_service_cart()
    item = SimpleNamespace(
        variant=_make_service_variant(active=False),
    )

    database.scalar.side_effect = [cart, item]

    remove_cart_item(
        database,
        cart.id,
        __import__("uuid").uuid4(),
        now=NOW,
    )

    database.delete.assert_called_once_with(item)
    database.flush.assert_called_once()


def test_remove_cart_item_rejects_missing_item():
    from app.modules.cart.services import (
        CartItemNotFoundError,
        remove_cart_item,
    )

    database = MagicMock()
    cart = _make_service_cart()
    database.scalar.side_effect = [cart, None]

    with pytest.raises(CartItemNotFoundError):
        remove_cart_item(
            database,
            cart.id,
            __import__("uuid").uuid4(),
            now=NOW,
        )

    database.delete.assert_not_called()
    database.flush.assert_not_called()


def test_list_cart_items_returns_database_items():
    from app.modules.cart.services import list_cart_items

    database = MagicMock()
    items = [SimpleNamespace(quantity=2), SimpleNamespace(quantity=1)]

    database.scalars.return_value.unique.return_value.all.return_value = items

    result = list_cart_items(database, __import__("uuid").uuid4())

    assert result == items


def test_calculate_cart_subtotal_excludes_unavailable_items():
    available_item = SimpleNamespace(
        variant=SimpleNamespace(price=Decimal("100.00")),
        quantity=2,
        is_available=True,
    )
    unavailable_item = SimpleNamespace(
        variant=SimpleNamespace(price=Decimal("49.90")),
        quantity=3,
        is_available=False,
    )

    result = calculate_cart_subtotal([available_item, unavailable_item])

    assert result == Decimal("200.00")


def test_list_cart_items_marks_unavailable_variants(monkeypatch):
    from uuid import uuid4

    from app.modules.cart import services as cart_services
    from app.modules.cart.services import list_cart_items

    database = MagicMock()
    product = SimpleNamespace(slug="produto-teste")

    available_variant = SimpleNamespace(
        id=uuid4(),
        is_active=True,
        product=product,
    )
    unavailable_variant = SimpleNamespace(
        id=uuid4(),
        is_active=True,
        product=product,
    )
    inactive_variant = SimpleNamespace(
        id=uuid4(),
        is_active=False,
        product=product,
    )

    items = [
        SimpleNamespace(variant=available_variant),
        SimpleNamespace(variant=unavailable_variant),
        SimpleNamespace(variant=inactive_variant),
    ]

    database.scalars.return_value.unique.return_value.all.return_value = items

    lookup = MagicMock(return_value={available_variant.id})
    monkeypatch.setattr(cart_services, "_public_variant_ids", lookup)

    result = list_cart_items(database, uuid4())

    assert result == items
    assert [item.is_available for item in result] == [True, False, False]
    lookup.assert_called_once_with(database, "produto-teste")


def test_update_rejects_quantity_increase_for_unavailable_product(monkeypatch):
    from app.modules.cart import services as cart_services
    from app.modules.cart.services import (
        CartProductUnavailableError,
        update_cart_item_quantity,
    )

    database = MagicMock()
    cart = _make_service_cart()
    item = SimpleNamespace(
        quantity=2,
        variant=_make_service_variant(),
    )

    database.scalar.side_effect = [cart, item]

    availability = MagicMock(return_value=False)
    monkeypatch.setattr(
        cart_services,
        "_is_variant_available",
        availability,
    )

    with pytest.raises(CartProductUnavailableError):
        update_cart_item_quantity(
            database,
            cart.id,
            __import__("uuid").uuid4(),
            3,
            now=NOW,
        )

    assert item.quantity == 2
    availability.assert_called_once_with(database, item.variant)
    database.flush.assert_not_called()


def test_update_allows_quantity_reduction_for_unavailable_product(monkeypatch):
    from app.modules.cart import services as cart_services
    from app.modules.cart.services import update_cart_item_quantity

    database = MagicMock()
    cart = _make_service_cart()
    item = SimpleNamespace(
        quantity=2,
        variant=_make_service_variant(),
    )

    database.scalar.side_effect = [cart, item]

    availability = MagicMock(return_value=False)
    monkeypatch.setattr(
        cart_services,
        "_is_variant_available",
        availability,
    )

    result = update_cart_item_quantity(
        database,
        cart.id,
        __import__("uuid").uuid4(),
        1,
        now=NOW,
    )

    assert result is item
    assert item.quantity == 1
    availability.assert_not_called()
    database.flush.assert_called_once()
