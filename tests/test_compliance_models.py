from sqlalchemy import CheckConstraint, UniqueConstraint, Uuid

from app.core.database import Base
from app.modules.catalog.models import Product
from app.modules.supplier_compliance.models import (
    ComplianceEvidence,
    ComplianceReview,
    ProductSupplier,
    Supplier,
)


def test_compliance_tables_are_registered():
    expected = {
        "product_suppliers",
        "compliance_reviews",
        "compliance_evidences",
    }

    assert expected.issubset(Base.metadata.tables.keys())


def test_product_supplier_uses_uuid_and_relationships():
    assert isinstance(ProductSupplier.__table__.c.id.type, Uuid)
    assert Product.supplier_links.property.back_populates == "product"
    assert Supplier.product_links.property.back_populates == "supplier"


def test_product_supplier_has_unique_product_supplier_pair():
    constraints = [
        constraint
        for constraint in ProductSupplier.__table__.constraints
        if isinstance(constraint, UniqueConstraint)
    ]

    assert any(
        {column.name for column in constraint.columns} == {"product_id", "supplier_id"}
        for constraint in constraints
    )


def test_compliance_review_starts_pending():
    column = ComplianceReview.__table__.c.status

    assert column.default.arg == "pending"
    assert column.server_default.arg.text == "'pending'"


def test_final_compliance_decision_requires_reviewer():
    constraints = {
        constraint.name: constraint
        for constraint in ComplianceReview.__table__.constraints
        if isinstance(constraint, CheckConstraint)
    }

    assert "ck_compliance_reviews_decision_audit" in constraints

    expression = str(constraints["ck_compliance_reviews_decision_audit"].sqltext)

    assert "reviewed_by_user_id IS NOT NULL" in expression
    assert "decided_at IS NOT NULL" in expression


def test_only_one_approved_review_per_source():
    indexes = {index.name: index for index in ComplianceReview.__table__.indexes}

    index = indexes["uq_compliance_reviews_one_approved_per_source"]

    assert index.unique is True
    assert "approved" in str(index.dialect_options["postgresql"]["where"])


def test_compliance_evidence_requires_a_source():
    constraints = {
        constraint.name for constraint in ComplianceEvidence.__table__.constraints
    }

    assert "ck_compliance_evidences_source" in constraints
    assert "ck_compliance_evidences_file_metadata" in constraints
    assert "ck_compliance_evidences_sha256" in constraints


def test_compliance_evidence_has_private_storage_and_auditing():
    columns = ComplianceEvidence.__table__.columns

    assert "storage_key" in columns
    assert "sha256" in columns
    assert "uploaded_by_user_id" in columns
    assert "public_url" not in columns


def test_compliance_foreign_keys_are_registered():
    product_supplier_fks = {
        item.target_fullname for item in ProductSupplier.__table__.foreign_keys
    }

    review_fks = {
        item.target_fullname for item in ComplianceReview.__table__.foreign_keys
    }

    evidence_fks = {
        item.target_fullname for item in ComplianceEvidence.__table__.foreign_keys
    }

    assert "products.id" in product_supplier_fks
    assert "suppliers.id" in product_supplier_fks
    assert "users.id" in product_supplier_fks

    assert "product_suppliers.id" in review_fks
    assert "users.id" in review_fks

    assert "compliance_reviews.id" in evidence_fks
    assert "supplier_documents.id" in evidence_fks
    assert "users.id" in evidence_fks


def test_evidence_starts_pending():
    column = ComplianceEvidence.__table__.c.verification_status

    assert column.default.arg == "pending"
    assert column.server_default.arg.text == "'pending'"


def test_evidence_verification_requires_auditing():
    constraints = {
        constraint.name: constraint
        for constraint in ComplianceEvidence.__table__.constraints
        if isinstance(constraint, CheckConstraint)
    }

    assert "ck_compliance_evidences_verification_audit" in constraints

    expression = str(constraints["ck_compliance_evidences_verification_audit"].sqltext)

    assert "verified_by_user_id IS NOT NULL" in expression
    assert "verified_at IS NOT NULL" in expression


def test_evidence_has_verified_by_user_relationship():
    foreign_keys = {
        item.target_fullname for item in ComplianceEvidence.__table__.foreign_keys
    }

    assert "users.id" in foreign_keys
    assert ComplianceEvidence.verified_by.property is not None


def test_compliance_history_does_not_use_delete_cascade():
    assert "delete" not in ProductSupplier.reviews.property.cascade
    assert "delete" not in ComplianceReview.evidences.property.cascade

    evidence_foreign_key = next(
        foreign_key
        for foreign_key in ComplianceEvidence.__table__.foreign_keys
        if foreign_key.column.table.name == "compliance_reviews"
    )

    assert evidence_foreign_key.ondelete == "RESTRICT"
