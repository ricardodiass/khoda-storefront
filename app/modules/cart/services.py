import hashlib
import secrets
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.modules.cart.models import Cart, CartItem
from app.modules.catalog.models import ProductVariant
from app.modules.catalog.storefront import get_public_product

CART_TTL = timedelta(days=30)
MAX_CART_QUANTITY = 99


class CartError(ValueError):
    pass


class CartNotActiveError(CartError):
    pass


class CartProductUnavailableError(CartError):
    pass


class CartItemNotFoundError(CartError):
    pass


class CartQuantityError(CartError):
    pass


def normalize_datetime(value: datetime | None = None) -> datetime:
    current = value or datetime.now(UTC)

    if current.tzinfo is None:
        return current.replace(tzinfo=UTC)

    return current.astimezone(UTC)


def generate_cart_token() -> str:
    return secrets.token_urlsafe(32)


def hash_cart_token(token: str) -> str:
    if not isinstance(token, str) or not token:
        raise ValueError("Token do carrinho inválido.")

    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_cart(
    database: Session,
    token: str,
    now: datetime | None = None,
) -> Cart:
    current_time = normalize_datetime(now)

    cart = Cart(
        token_hash=hash_cart_token(token),
        status="active",
        expires_at=current_time + CART_TTL,
    )

    database.add(cart)
    database.flush()

    return cart


def get_active_cart(
    database: Session,
    token: str | None,
    now: datetime | None = None,
) -> Cart | None:
    if not token:
        return None

    current_time = normalize_datetime(now)

    cart = database.scalar(
        select(Cart).where(Cart.token_hash == hash_cart_token(token))
    )

    if cart is None or cart.status != "active":
        return None

    if normalize_datetime(cart.expires_at) <= current_time:
        cart.status = "expired"
        database.flush()
        return None

    return cart


def _lock_active_cart(
    database: Session,
    cart_id: uuid.UUID,
    now: datetime | None = None,
) -> Cart:
    current_time = normalize_datetime(now)

    cart = database.scalar(select(Cart).where(Cart.id == cart_id).with_for_update())

    if (
        cart is None
        or cart.status != "active"
        or normalize_datetime(cart.expires_at) <= current_time
    ):
        raise CartNotActiveError("O carrinho não está ativo ou expirou.")

    return cart


def _validate_quantity(quantity: int) -> None:
    if (
        isinstance(quantity, bool)
        or not isinstance(quantity, int)
        or not 1 <= quantity <= MAX_CART_QUANTITY
    ):
        raise CartQuantityError(
            f"A quantidade deve estar entre 1 e {MAX_CART_QUANTITY}."
        )


def _public_variant_ids(
    database: Session,
    product_slug: str,
) -> set[uuid.UUID]:
    public_product = get_public_product(database, product_slug)

    if public_product is None:
        return set()

    return {variant.id for variant in public_product[1]}


def _is_variant_available(
    database: Session,
    variant: ProductVariant | None,
) -> bool:
    if variant is None or not variant.is_active or variant.product is None:
        return False

    return variant.id in _public_variant_ids(database, variant.product.slug)


def add_cart_item(
    database: Session,
    cart_id: uuid.UUID,
    variant_id: uuid.UUID,
    quantity: int = 1,
    now: datetime | None = None,
) -> CartItem:
    _validate_quantity(quantity)
    cart = _lock_active_cart(database, cart_id, now)

    variant = database.scalar(
        select(ProductVariant)
        .options(joinedload(ProductVariant.product))
        .where(ProductVariant.id == variant_id)
    )

    if not _is_variant_available(database, variant):
        raise CartProductUnavailableError(
            "Este produto ou variação não está disponível para venda."
        )

    item = database.scalar(
        select(CartItem)
        .where(
            CartItem.cart_id == cart.id,
            CartItem.product_variant_id == variant_id,
        )
        .with_for_update()
    )

    if item is None:
        item = CartItem(
            cart_id=cart.id,
            product_variant_id=variant_id,
            quantity=quantity,
        )
        database.add(item)
    else:
        new_quantity = item.quantity + quantity
        _validate_quantity(new_quantity)
        item.quantity = new_quantity

    database.flush()

    return item


def list_cart_items(
    database: Session,
    cart_id: uuid.UUID,
) -> list[CartItem]:
    statement = (
        select(CartItem)
        .options(joinedload(CartItem.variant).joinedload(ProductVariant.product))
        .where(CartItem.cart_id == cart_id)
        .order_by(CartItem.created_at, CartItem.id)
    )

    items = list(database.scalars(statement).unique().all())
    availability_cache: dict[str, set[uuid.UUID]] = {}

    for item in items:
        variant = getattr(item, "variant", None)

        if variant is None or not variant.is_active or variant.product is None:
            item.is_available = False
            continue

        product_slug = variant.product.slug

        if product_slug not in availability_cache:
            availability_cache[product_slug] = _public_variant_ids(
                database,
                product_slug,
            )

        item.is_available = variant.id in availability_cache[product_slug]

    return items


def update_cart_item_quantity(
    database: Session,
    cart_id: uuid.UUID,
    item_id: uuid.UUID,
    quantity: int,
    now: datetime | None = None,
) -> CartItem:
    _validate_quantity(quantity)
    cart = _lock_active_cart(database, cart_id, now)

    item = database.scalar(
        select(CartItem)
        .where(
            CartItem.id == item_id,
            CartItem.cart_id == cart.id,
        )
        .with_for_update()
    )

    if item is None:
        raise CartItemNotFoundError("Item não encontrado no carrinho.")

    if quantity > item.quantity and not _is_variant_available(
        database,
        item.variant,
    ):
        raise CartProductUnavailableError(
            "Este produto não está disponível para venda e não pode ter "
            "a quantidade aumentada."
        )

    item.quantity = quantity
    database.flush()

    return item


def remove_cart_item(
    database: Session,
    cart_id: uuid.UUID,
    item_id: uuid.UUID,
    now: datetime | None = None,
) -> None:
    cart = _lock_active_cart(database, cart_id, now)

    item = database.scalar(
        select(CartItem)
        .where(
            CartItem.id == item_id,
            CartItem.cart_id == cart.id,
        )
        .with_for_update()
    )

    if item is None:
        raise CartItemNotFoundError("Item não encontrado no carrinho.")

    database.delete(item)
    database.flush()


def calculate_cart_subtotal(items: Sequence[CartItem]) -> Decimal:
    return sum(
        (
            item.variant.price * item.quantity
            for item in items
            if getattr(item, "is_available", True)
        ),
        start=Decimal("0.00"),
    )
