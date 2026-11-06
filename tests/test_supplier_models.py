from sqlalchemy import UniqueConstraint, Uuid

from app.core.database import Base
from app.modules.supplier_compliance.models import Supplier, SupplierDocument


def test_supplier_tables_are_registered():
    assert "suppliers" in Base.metadata.tables
    assert "supplier_documents" in Base.metadata.tables


def test_supplier_uses_uuid():
    assert isinstance(Supplier.__table__.c.id.type, Uuid)


def test_supplier_has_default_pending_status():
    column = Supplier.__table__.c.status

    assert column.default.arg == "pending_review"
    assert column.server_default.arg.text == "'pending_review'"


def test_supplier_registration_is_unique_by_country():
    constraints = [
        constraint
        for constraint in Supplier.__table__.constraints
        if isinstance(constraint, UniqueConstraint)
    ]

    assert any(
        {column.name for column in constraint.columns}
        == {"country_code", "registration_number"}
        for constraint in constraints
    )


def test_supplier_document_has_private_storage_reference():
    columns = SupplierDocument.__table__.columns

    assert "storage_key" in columns
    assert "sha256" in columns
    assert "public_url" not in columns


def test_supplier_document_has_unique_storage_key():
    constraints = {
        constraint.name for constraint in SupplierDocument.__table__.constraints
    }

    assert "uq_supplier_documents_storage_key" in constraints


def test_supplier_document_has_foreign_keys():
    foreign_keys = {
        foreign_key.target_fullname
        for foreign_key in SupplierDocument.__table__.foreign_keys
    }

    assert "suppliers.id" in foreign_keys
    assert "users.id" in foreign_keys


def test_supplier_document_requires_positive_size():
    constraints = {
        constraint.name for constraint in SupplierDocument.__table__.constraints
    }

    assert "ck_supplier_documents_positive_size" in constraints
