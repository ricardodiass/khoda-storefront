from sqlalchemy import CheckConstraint, UniqueConstraint

from app.core.database import Base
from app.modules.cart.models import Cart, CartItem


def test_cart_tables_are_registered():
    assert {"carts", "cart_items"}.issubset(Base.metadata.tables.keys())


def test_cart_stores_only_token_hash():
    columns = Cart.__table__.columns

    assert "token_hash" in columns
    assert "token" not in columns
    assert columns.token_hash.type.length == 64

    constraints = {item.name for item in Cart.__table__.constraints}

    assert "uq_carts_token_hash" in constraints
    assert "ck_carts_token_hash_sha256" in constraints


def test_cart_has_valid_status_constraint():
    constraints = {item.name for item in Cart.__table__.constraints}

    assert "ck_carts_status" in constraints
    assert "ix_carts_status_expires_at" in {
        index.name for index in Cart.__table__.indexes
    }


def test_cart_item_has_quantity_limit():
    constraints = {
        item.name
        for item in CartItem.__table__.constraints
        if isinstance(item, CheckConstraint)
    }

    assert "ck_cart_items_quantity" in constraints


def test_cart_item_prevents_duplicate_variants():
    constraints = [
        item
        for item in CartItem.__table__.constraints
        if isinstance(item, UniqueConstraint)
    ]

    assert any(
        {column.name for column in item.columns} == {"cart_id", "product_variant_id"}
        for item in constraints
    )


def test_cart_item_foreign_keys_have_expected_delete_rules():
    foreign_keys = {
        foreign_key.target_fullname: foreign_key.ondelete
        for foreign_key in CartItem.__table__.foreign_keys
    }

    assert foreign_keys["carts.id"] == "CASCADE"
    assert foreign_keys["product_variants.id"] == "RESTRICT"


def test_cart_items_relationship_is_configured():
    assert Cart.items.property.back_populates == "cart"
    assert CartItem.cart.property.back_populates == "items"
