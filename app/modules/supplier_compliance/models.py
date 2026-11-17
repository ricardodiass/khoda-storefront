from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.modules.authentication.models import User
from app.modules.integration_auth.models import IntegrationClient

if TYPE_CHECKING:
    from app.modules.catalog.models import Product


class Supplier(Base):
    __tablename__ = "suppliers"

    __table_args__ = (
        UniqueConstraint(
            "country_code",
            "registration_number",
            name="uq_suppliers_country_registration",
        ),
        CheckConstraint(
            "country_code = upper(country_code)",
            name="ck_suppliers_country_code_uppercase",
        ),
        CheckConstraint(
            "status IN ('pending_review', 'under_review', "
            "'approved', 'suspended', 'rejected')",
            name="ck_suppliers_status",
        ),
        CheckConstraint(
            "registration_number IS NULL OR length(trim(registration_number)) > 0",
            name="ck_suppliers_registration_not_empty",
        ),
        CheckConstraint(
            "contact_email IS NULL OR contact_email = lower(contact_email)",
            name="ck_suppliers_email_lowercase",
        ),
        Index("ix_suppliers_status", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    legal_name: Mapped[str] = mapped_column(
        String(180),
        nullable=False,
    )

    trade_name: Mapped[str | None] = mapped_column(
        String(180),
        nullable=True,
    )

    country_code: Mapped[str] = mapped_column(
        String(2),
        default="BR",
        server_default=text("'BR'"),
        nullable=False,
    )

    registration_number: Mapped[str | None] = mapped_column(
        String(80),
        nullable=True,
    )

    contact_email: Mapped[str | None] = mapped_column(
        String(254),
        nullable=True,
    )

    website_url: Mapped[str | None] = mapped_column(
        String(2048),
        nullable=True,
    )

    status: Mapped[str] = mapped_column(
        String(24),
        default="pending_review",
        server_default=text("'pending_review'"),
        nullable=False,
    )

    created_by_user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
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

    created_by: Mapped[User] = relationship()

    documents: Mapped[list[SupplierDocument]] = relationship(
        back_populates="supplier",
        passive_deletes="all",
    )

    product_links: Mapped[list[ProductSupplier]] = relationship(
        "ProductSupplier",
        back_populates="supplier",
        passive_deletes="all",
    )


class SupplierDocument(Base):
    __tablename__ = "supplier_documents"

    __table_args__ = (
        UniqueConstraint(
            "storage_key",
            name="uq_supplier_documents_storage_key",
        ),
        CheckConstraint(
            "size_bytes > 0",
            name="ck_supplier_documents_positive_size",
        ),
        CheckConstraint(
            "length(sha256) = 64 AND sha256 = lower(sha256)",
            name="ck_supplier_documents_sha256",
        ),
        CheckConstraint(
            "expires_at IS NULL OR issued_at IS NULL OR expires_at >= issued_at",
            name="ck_supplier_documents_valid_dates",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    supplier_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("suppliers.id", ondelete="RESTRICT"),
        nullable=False,
    )

    document_type: Mapped[str] = mapped_column(
        String(60),
        nullable=False,
    )

    original_filename: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    storage_key: Mapped[str] = mapped_column(
        String(512),
        nullable=False,
    )

    media_type: Mapped[str] = mapped_column(
        String(127),
        nullable=False,
    )

    size_bytes: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
    )

    sha256: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
    )

    issued_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    uploaded_by_user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    supplier: Mapped[Supplier] = relationship(
        back_populates="documents",
    )

    uploaded_by: Mapped[User] = relationship()


class ProductSupplier(Base):
    __tablename__ = "product_suppliers"

    __table_args__ = (
        UniqueConstraint(
            "product_id",
            "supplier_id",
            name="uq_product_suppliers_product_supplier",
        ),
        UniqueConstraint(
            "id",
            "product_id",
            name="uq_product_suppliers_id_product",
        ),
        CheckConstraint(
            "supplier_reference IS NULL OR length(trim(supplier_reference)) > 0",
            name="ck_product_suppliers_reference",
        ),
        CheckConstraint(
            "("
            "created_by_user_id IS NOT NULL "
            "AND created_by_integration_client_id IS NULL"
            ") OR ("
            "created_by_user_id IS NULL "
            "AND created_by_integration_client_id IS NOT NULL"
            ")",
            name="ck_product_suppliers_exactly_one_creator",
        ),
        Index("ix_product_suppliers_supplier_id", "supplier_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    product_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("products.id", ondelete="RESTRICT"),
        nullable=False,
    )

    supplier_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("suppliers.id", ondelete="RESTRICT"),
        nullable=False,
    )

    supplier_reference: Mapped[str | None] = mapped_column(
        String(120),
        nullable=True,
    )

    notes: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default=text("true"),
        nullable=False,
    )

    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
    )

    created_by_integration_client_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "integration_clients.id",
            ondelete="RESTRICT",
            name="fk_product_suppliers_created_by_integration_client_id",
        ),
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

    product: Mapped[Product] = relationship(
        "Product",
        back_populates="supplier_links",
    )

    supplier: Mapped[Supplier] = relationship(
        back_populates="product_links",
    )

    created_by: Mapped[User | None] = relationship()

    created_by_integration_client: Mapped[IntegrationClient | None] = relationship()

    reviews: Mapped[list[ComplianceReview]] = relationship(
        back_populates="product_supplier",
        passive_deletes="all",
    )


class SupplierExternalIdentity(Base):
    __tablename__ = "supplier_external_identities"

    __table_args__ = (
        UniqueConstraint(
            "source_system",
            "source_id",
            name="uq_supplier_external_identities_source",
        ),
        UniqueConstraint(
            "source_system",
            "supplier_id",
            name="uq_supplier_external_identities_supplier",
        ),
        CheckConstraint(
            "length(trim(source_system)) > 0 "
            "AND source_system = trim(source_system) "
            "AND source_system = lower(source_system)",
            name="ck_supplier_external_identities_source_system_canonical",
        ),
        CheckConstraint(
            "length(trim(source_id)) > 0",
            name="ck_supplier_external_identities_source_id_not_empty",
        ),
        Index(
            "ix_supplier_external_identities_supplier_id",
            "supplier_id",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    supplier_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("suppliers.id", ondelete="RESTRICT"),
        nullable=False,
    )

    source_system: Mapped[str] = mapped_column(String(100), nullable=False)
    source_id: Mapped[str] = mapped_column(String(255), nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )


class ProductSupplierExternalIdentity(Base):
    __tablename__ = "product_supplier_external_identities"

    __table_args__ = (
        UniqueConstraint(
            "source_system",
            "source_id",
            name="uq_product_supplier_external_identities_source",
        ),
        UniqueConstraint(
            "source_system",
            "product_supplier_id",
            name="uq_product_supplier_external_identities_link",
        ),
        CheckConstraint(
            "length(trim(source_system)) > 0 "
            "AND source_system = trim(source_system) "
            "AND source_system = lower(source_system)",
            name="ck_product_supplier_external_identities_source_system",
        ),
        CheckConstraint(
            "length(trim(source_id)) > 0",
            name="ck_product_supplier_external_identities_source_id",
        ),
        Index(
            "ix_product_supplier_external_identities_link_id",
            "product_supplier_id",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    product_supplier_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("product_suppliers.id", ondelete="RESTRICT"),
        nullable=False,
    )

    source_system: Mapped[str] = mapped_column(String(100), nullable=False)
    source_id: Mapped[str] = mapped_column(String(255), nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )


class ProductVariantOffer(Base):
    __tablename__ = "product_variant_offers"

    __table_args__ = (
        ForeignKeyConstraint(
            ["product_supplier_id", "product_id"],
            ["product_suppliers.id", "product_suppliers.product_id"],
            ondelete="RESTRICT",
            name="fk_product_variant_offers_supplier_product",
        ),
        ForeignKeyConstraint(
            ["variant_id", "product_id"],
            ["product_variants.id", "product_variants.product_id"],
            ondelete="RESTRICT",
            name="fk_product_variant_offers_variant_product",
        ),
        Index(
            "ix_product_variant_offers_product_id",
            "product_id",
        ),
        CheckConstraint(
            "offer_type IN ('direct_fulfillment', 'replenishment')",
            name="ck_product_variant_offers_type",
        ),
        CheckConstraint(
            "lead_time_days IS NULL OR lead_time_days >= 0",
            name="ck_product_variant_offers_lead_time",
        ),
        CheckConstraint(
            "supplier_sku IS NULL OR length(trim(supplier_sku)) > 0",
            name="ck_product_variant_offers_supplier_sku",
        ),
        Index(
            "ix_product_variant_offers_product_supplier_id",
            "product_supplier_id",
        ),
        Index(
            "ix_product_variant_offers_variant_id",
            "variant_id",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    product_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        nullable=False,
    )

    product_supplier_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        nullable=False,
    )

    variant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        nullable=False,
    )

    offer_type: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
    )

    supplier_sku: Mapped[str | None] = mapped_column(
        String(120),
        nullable=True,
    )

    lead_time_days: Mapped[int | None] = mapped_column(
        Integer,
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


class ProductVariantOfferExternalIdentity(Base):
    __tablename__ = "product_variant_offer_external_identities"

    __table_args__ = (
        UniqueConstraint(
            "source_system",
            "source_id",
            name="uq_product_variant_offer_external_identities_source",
        ),
        UniqueConstraint(
            "source_system",
            "offer_id",
            name="uq_product_variant_offer_external_identities_offer",
        ),
        CheckConstraint(
            "length(trim(source_system)) > 0 "
            "AND source_system = trim(source_system) "
            "AND source_system = lower(source_system)",
            name="ck_product_variant_offer_external_identities_source_system",
        ),
        CheckConstraint(
            "length(trim(source_id)) > 0",
            name="ck_product_variant_offer_external_identities_source_id",
        ),
        Index(
            "ix_product_variant_offer_external_identities_offer_id",
            "offer_id",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    offer_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("product_variant_offers.id", ondelete="RESTRICT"),
        nullable=False,
    )

    source_system: Mapped[str] = mapped_column(String(100), nullable=False)
    source_id: Mapped[str] = mapped_column(String(255), nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )


class ComplianceReview(Base):
    __tablename__ = "compliance_reviews"

    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'approved', 'rejected', 'expired')",
            name="ck_compliance_reviews_status",
        ),
        CheckConstraint(
            "("
            "status = 'pending' "
            "AND reviewed_by_user_id IS NULL "
            "AND decided_at IS NULL"
            ") OR ("
            "status IN ('approved', 'rejected', 'expired') "
            "AND reviewed_by_user_id IS NOT NULL "
            "AND decided_at IS NOT NULL"
            ")",
            name="ck_compliance_reviews_decision_audit",
        ),
        CheckConstraint(
            "decided_at IS NULL OR valid_until IS NULL OR valid_until >= decided_at",
            name="ck_compliance_reviews_valid_dates",
        ),
        CheckConstraint(
            "product_snapshot_sha256 IS NULL "
            "OR length(product_snapshot_sha256) = 64",
            name="ck_compliance_reviews_snapshot_hash_length",
        ),
        Index(
            "ix_compliance_reviews_product_supplier_status",
            "product_supplier_id",
            "status",
        ),
        Index(
            "uq_compliance_reviews_one_approved_per_source",
            "product_supplier_id",
            unique=True,
            postgresql_where=text("status = 'approved'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    product_supplier_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("product_suppliers.id", ondelete="RESTRICT"),
        nullable=False,
    )

    status: Mapped[str] = mapped_column(
        String(24),
        default="pending",
        server_default=text("'pending'"),
        nullable=False,
    )

    decision_notes: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    product_snapshot_sha256: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
    )

    reviewed_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
    )

    decided_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    valid_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    product_supplier: Mapped[ProductSupplier] = relationship(
        back_populates="reviews",
    )

    reviewed_by: Mapped[User | None] = relationship()

    evidences: Mapped[list[ComplianceEvidence]] = relationship(
        back_populates="review",
        passive_deletes="all",
    )


class ComplianceEvidence(Base):
    __tablename__ = "compliance_evidences"

    __table_args__ = (
        UniqueConstraint(
            "storage_key",
            name="uq_compliance_evidences_storage_key",
        ),
        CheckConstraint(
            "supplier_document_id IS NOT NULL "
            "OR storage_key IS NOT NULL "
            "OR source_reference IS NOT NULL",
            name="ck_compliance_evidences_source",
        ),
        CheckConstraint(
            "("
            "storage_key IS NULL "
            "AND original_filename IS NULL "
            "AND media_type IS NULL "
            "AND size_bytes IS NULL "
            "AND sha256 IS NULL"
            ") OR ("
            "storage_key IS NOT NULL "
            "AND original_filename IS NOT NULL "
            "AND media_type IS NOT NULL "
            "AND size_bytes > 0 "
            "AND sha256 IS NOT NULL"
            ")",
            name="ck_compliance_evidences_file_metadata",
        ),
        CheckConstraint(
            "sha256 IS NULL OR (length(sha256) = 64 AND sha256 = lower(sha256))",
            name="ck_compliance_evidences_sha256",
        ),
        CheckConstraint(
            "verification_status IN ('pending', 'verified', 'rejected')",
            name="ck_compliance_evidences_verification_status",
        ),
        CheckConstraint(
            "("
            "verification_status = 'pending' "
            "AND verified_by_user_id IS NULL "
            "AND verified_at IS NULL"
            ") OR ("
            "verification_status IN ('verified', 'rejected') "
            "AND verified_by_user_id IS NOT NULL "
            "AND verified_at IS NOT NULL"
            ")",
            name="ck_compliance_evidences_verification_audit",
        ),
        Index(
            "ix_compliance_evidences_review_id",
            "compliance_review_id",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )

    compliance_review_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("compliance_reviews.id", ondelete="RESTRICT"),
        nullable=False,
    )

    supplier_document_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("supplier_documents.id", ondelete="RESTRICT"),
        nullable=True,
    )

    evidence_type: Mapped[str] = mapped_column(
        String(60),
        nullable=False,
    )

    description: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    storage_key: Mapped[str | None] = mapped_column(
        String(512),
        nullable=True,
    )

    source_reference: Mapped[str | None] = mapped_column(
        String(2048),
        nullable=True,
    )

    original_filename: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )

    media_type: Mapped[str | None] = mapped_column(
        String(127),
        nullable=True,
    )

    size_bytes: Mapped[int | None] = mapped_column(
        BigInteger,
        nullable=True,
    )

    sha256: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
    )

    verification_status: Mapped[str] = mapped_column(
        String(16),
        default="pending",
        server_default=text("'pending'"),
        nullable=False,
    )

    verified_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
    )

    verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    uploaded_by_user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    review: Mapped[ComplianceReview] = relationship(
        back_populates="evidences",
    )

    supplier_document: Mapped[SupplierDocument | None] = relationship()

    uploaded_by: Mapped[User] = relationship(
        foreign_keys=[uploaded_by_user_id],
    )

    verified_by: Mapped[User | None] = relationship(
        foreign_keys=[verified_by_user_id],
    )
