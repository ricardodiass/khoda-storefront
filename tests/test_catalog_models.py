from sqlalchemy import Numeric, UniqueConstraint, Uuid

from app.core.database import Base
from app.modules.catalog.models import (
    Brand,
    Category,
    Product,
    ProductImage,
    ProductVariant,
)


def test_catalog_tables_are_registered():
    expected = {
        "brands",
        "categories",
        "products",
        "product_variants",
        "product_images",
    }

    assert expected.issubset(Base.metadata.tables.keys())


def test_brand_uses_uuid_and_unique_slug():
    assert isinstance(Brand.__table__.c.id.type, Uuid)

    constraints = {constraint.name for constraint in Brand.__table__.constraints}

    assert "uq_brands_slug" in constraints


def test_category_supports_parent_relationship():
    foreign_keys = {
        foreign_key.target_fullname for foreign_key in Category.__table__.foreign_keys
    }

    assert "categories.id" in foreign_keys
    assert Category.parent.property.back_populates == "children"
    assert Category.children.property.back_populates == "parent"


def test_product_starts_as_draft():
    column = Product.__table__.c.status

    assert column.default.arg == "draft"
    assert column.server_default.arg.text == "'draft'"


def test_product_has_brand_and_category_foreign_keys():
    foreign_keys = {
        foreign_key.target_fullname for foreign_key in Product.__table__.foreign_keys
    }

    assert "brands.id" in foreign_keys
    assert "categories.id" in foreign_keys


def test_product_variant_uses_decimal_prices():
    columns = ProductVariant.__table__.columns

    assert isinstance(columns.price.type, Numeric)
    assert isinstance(columns.compare_at_price.type, Numeric)
    assert columns.price.type.precision == 12
    assert columns.price.type.scale == 2


def test_product_variant_has_unique_sku_and_combination():
    constraints = [
        constraint
        for constraint in ProductVariant.__table__.constraints
        if isinstance(constraint, UniqueConstraint)
    ]

    assert any(
        {column.name for column in constraint.columns} == {"sku"}
        for constraint in constraints
    )

    assert any(
        {column.name for column in constraint.columns}
        == {"product_id", "size_system", "size_value", "color"}
        for constraint in constraints
    )


def test_product_image_has_private_storage_reference_and_primary_index():
    assert "storage_key" in ProductImage.__table__.columns
    assert "public_url" not in ProductImage.__table__.columns

    indexes = {index.name: index for index in ProductImage.__table__.indexes}

    primary_index = indexes["uq_product_images_primary_per_product"]

    assert primary_index.unique is True
    assert primary_index.dialect_options["postgresql"]["where"] is not None
