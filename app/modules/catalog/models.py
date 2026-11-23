from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base

if TYPE_CHECKING:
    from app.modules.supplier_compliance.models import ProductSupplier


class Brand(Base):
    __tablename__ = "brands"

    __table_args__ = (
        UniqueConstraint("slug", name="uq_brands_slug"),
        CheckConstraint(
            "slug = lower(slug)",
            name="ck_brands_slug_lowercase",
        ),
        CheckConstraint(
            "length(trim(name)) > 0",
            name="ck_brands_name_not_empty",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    name: Mapped[str] = mapped_column(
        String(120),
        nullable=False,
    )

    slug: Mapped[str] = mapped_column(
        String(140),
        nullable=False,
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default=text("true"),
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    products: Mapped[list[Product]] = relationship(
        back_populates="brand",
    )

    external_identities: Mapped[list[BrandExternalIdentity]] = relationship(
        back_populates="brand",
        passive_deletes="all",
    )


class BrandExternalIdentity(Base):
    __tablename__ = "brand_external_identities"

    __table_args__ = (
        UniqueConstraint(
            "source_system", "source_id", name="uq_brand_external_identities_source"
        ),
        UniqueConstraint(
            "source_system", "brand_id", name="uq_brand_external_identities_brand"
        ),
        CheckConstraint(
            "length(trim(source_system)) > 0 "
            "AND source_system = trim(source_system) "
            "AND source_system = lower(source_system)",
            name="ck_brand_external_identities_source_system_canonical",
        ),
        CheckConstraint(
            "length(trim(source_id)) > 0",
            name="ck_brand_external_identities_source_id_not_empty",
        ),
        Index("ix_brand_external_identities_brand_id", "brand_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    brand_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("brands.id", ondelete="RESTRICT"),
        nullable=False,
    )
    source_system: Mapped[str] = mapped_column(String(100), nullable=False)
    source_id: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    brand: Mapped[Brand] = relationship(back_populates="external_identities")


class Category(Base):
    __tablename__ = "categories"

    __table_args__ = (
        UniqueConstraint("slug", name="uq_categories_slug"),
        CheckConstraint(
            "slug = lower(slug)",
            name="ck_categories_slug_lowercase",
        ),
        CheckConstraint(
            "length(trim(name)) > 0",
            name="ck_categories_name_not_empty",
        ),
        Index("ix_categories_parent_id", "parent_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("categories.id", ondelete="RESTRICT"),
        nullable=True,
    )

    name: Mapped[str] = mapped_column(
        String(120),
        nullable=False,
    )

    slug: Mapped[str] = mapped_column(
        String(140),
        nullable=False,
    )

    description: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default=text("true"),
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    parent: Mapped[Category | None] = relationship(
        back_populates="children",
        remote_side=lambda: [Category.id],
    )

    children: Mapped[list[Category]] = relationship(
        back_populates="parent",
    )

    products: Mapped[list[Product]] = relationship(
        back_populates="category",
    )

    external_identities: Mapped[list[CategoryExternalIdentity]] = relationship(
        back_populates="category",
        passive_deletes="all",
    )


class CategoryExternalIdentity(Base):
    __tablename__ = "category_external_identities"

    __table_args__ = (
        UniqueConstraint(
            "source_system",
            "source_id",
            name="uq_category_external_identities_source",
        ),
        UniqueConstraint(
            "source_system",
            "category_id",
            name="uq_category_external_identities_category",
        ),
        CheckConstraint(
            "length(trim(source_system)) > 0 "
            "AND source_system = trim(source_system) "
            "AND source_system = lower(source_system)",
            name="ck_category_external_identities_source_system_canonical",
        ),
        CheckConstraint(
            "length(trim(source_id)) > 0",
            name="ck_category_external_identities_source_id_not_empty",
        ),
        Index("ix_category_external_identities_category_id", "category_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    category_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("categories.id", ondelete="RESTRICT"),
        nullable=False,
    )
    source_system: Mapped[str] = mapped_column(String(100), nullable=False)
    source_id: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    category: Mapped[Category] = relationship(back_populates="external_identities")


class Product(Base):
    __tablename__ = "products"

    __table_args__ = (
        UniqueConstraint("slug", name="uq_products_slug"),
        CheckConstraint(
            "slug = lower(slug)",
            name="ck_products_slug_lowercase",
        ),
        CheckConstraint(
            "status IN ('draft', 'under_review', 'published', 'archived')",
            name="ck_products_status",
        ),
        CheckConstraint(
            "length(trim(name)) > 0",
            name="ck_products_name_not_empty",
        ),
        Index("ix_products_status", "status"),
        Index("ix_products_category_id", "category_id"),
        Index("ix_products_brand_id", "brand_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    brand_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("brands.id", ondelete="RESTRICT"),
        nullable=False,
    )

    category_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("categories.id", ondelete="RESTRICT"),
        nullable=False,
    )

    name: Mapped[str] = mapped_column(
        String(180),
        nullable=False,
    )

    slug: Mapped[str] = mapped_column(
        String(200),
        nullable=False,
    )

    short_description: Mapped[str | None] = mapped_column(
        String(280),
        nullable=True,
    )

    description: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    status: Mapped[str] = mapped_column(
        String(24),
        default="draft",
        server_default=text("'draft'"),
        nullable=False,
    )

    published_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    brand: Mapped[Brand] = relationship(
        back_populates="products",
    )

    category: Mapped[Category] = relationship(
        back_populates="products",
    )

    variants: Mapped[list[ProductVariant]] = relationship(
        back_populates="product",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    images: Mapped[list[ProductImage]] = relationship(
        back_populates="product",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    supplier_links: Mapped[list[ProductSupplier]] = relationship(
        "ProductSupplier",
        back_populates="product",
        passive_deletes="all",
    )

    external_identities: Mapped[list[ProductExternalIdentity]] = relationship(
        back_populates="product",
        passive_deletes="all",
    )


class ProductExternalIdentity(Base):
    __tablename__ = "product_external_identities"

    __table_args__ = (
        UniqueConstraint(
            "source_system",
            "source_id",
            name="uq_product_external_identities_source",
        ),
        UniqueConstraint(
            "source_system",
            "product_id",
            name="uq_product_external_identities_product",
        ),
        CheckConstraint(
            "length(trim(source_system)) > 0 "
            "AND source_system = trim(source_system) "
            "AND source_system = lower(source_system)",
            name="ck_product_external_identities_source_system_canonical",
        ),
        CheckConstraint(
            "length(trim(source_id)) > 0",
            name="ck_product_external_identities_source_id_not_empty",
        ),
        CheckConstraint(
            "source_revision >= 0",
            name="ck_product_external_identities_revision_nonnegative",
        ),
        CheckConstraint(
            "snapshot_sha256 IS NULL OR length(snapshot_sha256) = 64",
            name="ck_product_external_identities_hash_length",
        ),
        Index("ix_product_external_identities_product_id", "product_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    product_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("products.id", ondelete="RESTRICT"),
        nullable=False,
    )
    source_system: Mapped[str] = mapped_column(String(100), nullable=False)
    source_id: Mapped[str] = mapped_column(String(255), nullable=False)
    source_revision: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0"), nullable=False
    )
    snapshot_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    product: Mapped[Product] = relationship(back_populates="external_identities")


class ProductVariant(Base):
    __tablename__ = "product_variants"

    __table_args__ = (
        UniqueConstraint("sku", name="uq_product_variants_sku"),
        UniqueConstraint(
            "id",
            "product_id",
            name="uq_product_variants_id_product",
        ),
        UniqueConstraint(
            "product_id",
            "size_system",
            "size_value",
            "color",
            name="uq_product_variants_product_size_color",
        ),
        CheckConstraint(
            "sku = upper(sku) AND length(trim(sku)) > 0",
            name="ck_product_variants_sku",
        ),
        CheckConstraint(
            "size_system IN ('BR', 'US', 'EU', 'UK')",
            name="ck_product_variants_size_system",
        ),
        CheckConstraint(
            "size_value > 0",
            name="ck_product_variants_positive_size",
        ),
        CheckConstraint(
            "fulfillment_mode IN ('OWN_STOCK', 'SUPPLIER_DIRECT')",
            name="ck_product_variants_fulfillment_mode",
        ),
        CheckConstraint(
            "price > 0",
            name="ck_product_variants_positive_price",
        ),
        CheckConstraint(
            "compare_at_price IS NULL OR compare_at_price >= price",
            name="ck_product_variants_compare_price",
        ),
        CheckConstraint(
            "length(currency) = 3 AND currency = upper(currency)",
            name="ck_product_variants_currency",
        ),
        Index("ix_product_variants_product_id", "product_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    product_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("products.id", ondelete="CASCADE"),
        nullable=False,
    )

    sku: Mapped[str] = mapped_column(
        String(80),
        nullable=False,
    )

    size_system: Mapped[str] = mapped_column(
        String(2),
        nullable=False,
    )

    size_value: Mapped[Decimal] = mapped_column(
        Numeric(5, 2),
        nullable=False,
    )

    color: Mapped[str] = mapped_column(
        String(60),
        nullable=False,
    )

    fulfillment_mode: Mapped[str] = mapped_column(
        String(24),
        default="OWN_STOCK",
        server_default=text("'OWN_STOCK'"),
        nullable=False,
    )

    price: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
    )

    compare_at_price: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 2),
        nullable=True,
    )

    currency: Mapped[str] = mapped_column(
        String(3),
        default="BRL",
        server_default=text("'BRL'"),
        nullable=False,
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default=text("true"),
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    product: Mapped[Product] = relationship(
        back_populates="variants",
    )

    external_identities: Mapped[list[ProductVariantExternalIdentity]] = relationship(
        back_populates="variant",
        passive_deletes="all",
    )


class ProductVariantExternalIdentity(Base):
    __tablename__ = "product_variant_external_identities"

    __table_args__ = (
        UniqueConstraint(
            "source_system",
            "source_id",
            name="uq_product_variant_external_identities_source",
        ),
        UniqueConstraint(
            "source_system",
            "variant_id",
            name="uq_product_variant_external_identities_variant",
        ),
        CheckConstraint(
            "length(trim(source_system)) > 0 "
            "AND source_system = trim(source_system) "
            "AND source_system = lower(source_system)",
            name="ck_product_variant_external_identities_source_system_canonical",
        ),
        CheckConstraint(
            "length(trim(source_id)) > 0",
            name="ck_product_variant_external_identities_source_id_not_empty",
        ),
        Index(
            "ix_product_variant_external_identities_variant_id",
            "variant_id",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    variant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("product_variants.id", ondelete="RESTRICT"),
        nullable=False,
    )
    source_system: Mapped[str] = mapped_column(String(100), nullable=False)
    source_id: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    variant: Mapped[ProductVariant] = relationship(back_populates="external_identities")


class ProductImage(Base):
    __tablename__ = "product_images"

    __table_args__ = (
        UniqueConstraint(
            "storage_key",
            name="uq_product_images_storage_key",
        ),
        UniqueConstraint(
            "source_system",
            "source_id",
            name="uq_product_images_source_identity",
        ),
        CheckConstraint(
            "(source_system IS NULL AND source_id IS NULL) OR "
            "(source_system IS NOT NULL AND source_id IS NOT NULL)",
            name="ck_product_images_source_identity_pair",
        ),
        CheckConstraint(
            "sort_order >= 0",
            name="ck_product_images_sort_order",
        ),
        Index(
            "uq_product_images_primary_per_product",
            "product_id",
            unique=True,
            postgresql_where=text("is_primary IS TRUE"),
        ),
        Index(
            "ix_product_images_product_order",
            "product_id",
            "sort_order",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    product_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("products.id", ondelete="CASCADE"),
        nullable=False,
    )

    storage_key: Mapped[str] = mapped_column(
        String(512),
        nullable=False,
    )

    source_system: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )

    source_id: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )

    media_type: Mapped[str | None] = mapped_column(
        String(127),
        nullable=True,
    )

    size_bytes: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    sha256: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
    )

    alt_text: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    sort_order: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default=text("0"),
        nullable=False,
    )

    is_primary: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default=text("false"),
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    product: Mapped[Product] = relationship(
        back_populates="images",
    )
