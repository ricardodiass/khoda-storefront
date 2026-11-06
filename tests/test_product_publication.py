import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session

from app.modules.catalog.services import (
    ProductPublicationError,
    normalize_datetime,
    publish_product,
)

NOW = datetime(2026, 11, 6, 15, 0, tzinfo=UTC)


def make_evidence(status="verified", verified=True):
    return SimpleNamespace(
        verification_status=status,
        verified_by_user_id=uuid.uuid4() if verified else None,
        verified_at=NOW - timedelta(hours=1) if verified else None,
    )


def make_review(
    status="approved",
    reviewer=True,
    decided=True,
    valid_until=None,
    evidences=None,
):
    return SimpleNamespace(
        status=status,
        reviewed_by_user_id=uuid.uuid4() if reviewer else None,
        decided_at=NOW - timedelta(days=1) if decided else None,
        valid_until=valid_until,
        evidences=evidences if evidences is not None else [make_evidence()],
    )


def make_origin(
    supplier_status="approved",
    active=True,
    reviews=None,
):
    return SimpleNamespace(
        supplier=SimpleNamespace(status=supplier_status),
        is_active=active,
        reviews=reviews if reviews is not None else [make_review()],
    )


def make_database(product, origins=None):
    database = Mock(spec=Session)
    database.scalar.return_value = product
    available_origins = origins or []

    def query_origins(statement):
        compiled = statement.compile(dialect=postgresql.dialect())
        sql = " ".join(str(compiled).lower().split())
        parameters = {str(value).lower() for value in compiled.params.values()}

        if "product_suppliers.is_active is true" not in sql:
            raise AssertionError("Consulta não filtra associações inativas.")

        if "suppliers.status =" not in sql or "approved" not in parameters:
            raise AssertionError("Consulta não exige fornecedor aprovado.")

        if product.id not in compiled.params.values():
            raise AssertionError("Consulta não está vinculada ao produto correto.")

        filtered_origins = [
            origin
            for origin in available_origins
            if origin.is_active and origin.supplier.status == "approved"
        ]

        result = Mock()
        result.unique.return_value.all.return_value = filtered_origins
        return result

    database.scalars.side_effect = query_origins

    return database


def make_product(status="draft"):
    return SimpleNamespace(
        id=uuid.uuid4(),
        status=status,
        published_at=None,
    )


def test_publish_product_with_valid_origin():
    product = make_product()
    database = make_database(product, [make_origin()])

    result = publish_product(database, product.id, NOW)

    assert result.status == "published"
    assert result.published_at == NOW
    database.flush.assert_called_once()


def test_publication_fails_when_product_does_not_exist():
    database = make_database(None)

    with pytest.raises(
        ProductPublicationError,
        match="Produto não encontrado",
    ):
        publish_product(database, uuid.uuid4(), NOW)

    database.flush.assert_not_called()


def test_publication_fails_when_product_status_is_invalid():
    product = make_product("published")
    database = make_database(product, [make_origin()])

    with pytest.raises(
        ProductPublicationError,
        match="Somente produtos",
    ):
        publish_product(database, product.id, NOW)

    database.scalars.assert_not_called()
    database.flush.assert_not_called()


def test_publication_fails_without_approved_supplier():
    product = make_product()
    database = make_database(
        product,
        [make_origin(supplier_status="pending_review")],
    )

    with pytest.raises(
        ProductPublicationError,
        match="sem origem comercial elegível",
    ):
        publish_product(database, product.id, NOW)

    database.flush.assert_not_called()


def test_publication_fails_with_inactive_supplier_relationship():
    product = make_product()
    database = make_database(
        product,
        [make_origin(active=False)],
    )

    with pytest.raises(ProductPublicationError):
        publish_product(database, product.id, NOW)

    database.flush.assert_not_called()


def test_publication_fails_with_pending_review():
    product = make_product()
    database = make_database(
        product,
        [make_origin(reviews=[make_review(status="pending")])],
    )

    with pytest.raises(ProductPublicationError):
        publish_product(database, product.id, NOW)

    database.flush.assert_not_called()


def test_publication_fails_when_review_has_no_reviewer():
    product = make_product()
    database = make_database(
        product,
        [make_origin(reviews=[make_review(reviewer=False, decided=False)])],
    )

    with pytest.raises(ProductPublicationError):
        publish_product(database, product.id, NOW)

    database.flush.assert_not_called()


def test_publication_fails_when_review_is_expired():
    product = make_product()
    expired_review = make_review(
        valid_until=NOW - timedelta(seconds=1),
    )
    database = make_database(
        product,
        [make_origin(reviews=[expired_review])],
    )

    with pytest.raises(ProductPublicationError):
        publish_product(database, product.id, NOW)

    database.flush.assert_not_called()


def test_publication_fails_without_evidence():
    product = make_product()
    database = make_database(
        product,
        [make_origin(reviews=[make_review(evidences=[])])],
    )

    with pytest.raises(ProductPublicationError):
        publish_product(database, product.id, NOW)

    database.flush.assert_not_called()


def test_publication_fails_with_unverified_evidence():
    product = make_product()
    database = make_database(
        product,
        [
            make_origin(
                reviews=[
                    make_review(
                        evidences=[make_evidence(status="pending", verified=False)]
                    )
                ]
            )
        ],
    )

    with pytest.raises(ProductPublicationError):
        publish_product(database, product.id, NOW)

    database.flush.assert_not_called()


def test_publication_fails_when_evidence_has_no_verifier():
    product = make_product()
    database = make_database(
        product,
        [make_origin(reviews=[make_review(evidences=[make_evidence(verified=False)])])],
    )

    with pytest.raises(ProductPublicationError):
        publish_product(database, product.id, NOW)

    database.flush.assert_not_called()


def test_normalize_datetime_accepts_naive_datetime():
    naive = datetime(2026, 11, 6, 15, 0)

    result = normalize_datetime(naive)

    assert result.tzinfo == UTC
    assert result.hour == 15
