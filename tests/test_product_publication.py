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
    snapshot_sha256=None,
):
    return SimpleNamespace(
        status=status,
        reviewed_by_user_id=uuid.uuid4() if reviewer else None,
        decided_at=NOW - timedelta(days=1) if decided else None,
        valid_until=valid_until,
        product_snapshot_sha256=snapshot_sha256,
        evidences=evidences if evidences is not None else [make_evidence()],
    )


def make_origin(
    supplier_status="approved",
    active=True,
    reviews=None,
):
    return SimpleNamespace(
        id=uuid.uuid4(),
        supplier=SimpleNamespace(status=supplier_status),
        is_active=active,
        reviews=reviews if reviews is not None else [make_review()],
    )


def make_database(product, origins=None, offers=None):
    database = Mock(spec=Session)
    database.scalar.return_value = product
    available_origins = origins or []
    available_offers = offers or []

    def query_origins(statement):
        compiled = statement.compile(dialect=postgresql.dialect())
        sql = " ".join(str(compiled).lower().split())
        parameters = {str(value).lower() for value in compiled.params.values()}

        if "product_variant_offers" in sql:
            required_conditions = (
                "product_variant_offers.product_id =",
                "product_variant_offers.variant_id in",
                "product_variant_offers.product_supplier_id in",
                "product_variant_offers.offer_type =",
                "product_variant_offers.is_active is true",
            )
            for condition in required_conditions:
                if condition not in sql:
                    raise AssertionError(
                        f"Consulta de ofertas sem condição: {condition}"
                    )

            if product.id not in compiled.params.values():
                raise AssertionError(
                    "Consulta de ofertas não está vinculada ao produto."
                )

            if "direct_fulfillment" not in parameters:
                raise AssertionError(
                    "Consulta não exige oferta direct_fulfillment."
                )

            eligible_origin_ids = {
                origin.id
                for origin in available_origins
                if origin.is_active
                and origin.supplier.status == "approved"
                and any(
                    review.status == "approved"
                    and review.reviewed_by_user_id is not None
                    and review.decided_at is not None
                    and review.evidences
                    and all(
                        evidence.verification_status == "verified"
                        and evidence.verified_by_user_id is not None
                        and evidence.verified_at is not None
                        for evidence in review.evidences
                    )
                    for review in origin.reviews
                )
            }

            offered_variant_ids = [
                offer.variant_id
                for offer in available_offers
                if offer.product_id == product.id
                and offer.product_supplier_id in eligible_origin_ids
                and offer.offer_type == "direct_fulfillment"
                and offer.is_active
            ]

            result = Mock()
            result.all.return_value = offered_variant_ids
            return result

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
        variants=[],
    )


def make_variant(fulfillment_mode="SUPPLIER_DIRECT", active=True):
    return SimpleNamespace(
        id=uuid.uuid4(),
        fulfillment_mode=fulfillment_mode,
        is_active=active,
    )


def make_offer(
    product_id,
    supplier_link_id,
    variant_id,
    offer_type="direct_fulfillment",
    active=True,
):
    return SimpleNamespace(
        product_id=product_id,
        product_supplier_id=supplier_link_id,
        variant_id=variant_id,
        offer_type=offer_type,
        is_active=active,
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



def test_external_product_rejects_review_from_old_snapshot():
    product = make_product()
    product.external_identities = [
        SimpleNamespace(snapshot_sha256="b" * 64)
    ]
    review = make_review(snapshot_sha256="a" * 64)
    database = make_database(product, [make_origin(reviews=[review])])

    with pytest.raises(ProductPublicationError):
        publish_product(database, product.id, NOW)

    database.flush.assert_not_called()


def test_external_product_accepts_review_for_current_snapshot():
    current_hash = "a" * 64
    product = make_product()
    product.external_identities = [
        SimpleNamespace(snapshot_sha256=current_hash)
    ]
    review = make_review(snapshot_sha256=current_hash)
    database = make_database(product, [make_origin(reviews=[review])])

    result = publish_product(database, product.id, NOW)

    assert result.status == "published"
    database.flush.assert_called_once()


def test_publication_fails_when_direct_variant_has_no_offer():
    product = make_product()
    origin = make_origin()
    variant = make_variant()
    product.variants = [variant]
    database = make_database(product, [origin])

    with pytest.raises(ProductPublicationError, match="direct_fulfillment"):
        publish_product(database, product.id, NOW)

    database.flush.assert_not_called()


def test_publication_fails_when_direct_variant_has_only_replenishment_offer():
    product = make_product()
    origin = make_origin()
    variant = make_variant()
    product.variants = [variant]

    offer = make_offer(
        product.id,
        origin.id,
        variant.id,
        offer_type="replenishment",
    )
    database = make_database(product, [origin], [offer])

    with pytest.raises(ProductPublicationError, match="direct_fulfillment"):
        publish_product(database, product.id, NOW)

    database.flush.assert_not_called()


def test_publication_fails_when_direct_variant_offer_is_inactive():
    product = make_product()
    origin = make_origin()
    variant = make_variant()
    product.variants = [variant]

    offer = make_offer(
        product.id,
        origin.id,
        variant.id,
        active=False,
    )
    database = make_database(product, [origin], [offer])

    with pytest.raises(ProductPublicationError, match="direct_fulfillment"):
        publish_product(database, product.id, NOW)

    database.flush.assert_not_called()


def test_publication_succeeds_when_direct_variant_has_eligible_offer():
    product = make_product()
    origin = make_origin()
    variant = make_variant()
    product.variants = [variant]

    offer = make_offer(product.id, origin.id, variant.id)
    database = make_database(product, [origin], [offer])

    result = publish_product(database, product.id, NOW)

    assert result.status == "published"
    assert result.published_at == NOW
    database.flush.assert_called_once()


def test_publication_fails_when_offer_belongs_to_noncompliant_supplier():
    product = make_product()
    eligible_origin = make_origin()
    noncompliant_origin = make_origin(
        reviews=[make_review(status="pending")]
    )
    variant = make_variant()
    product.variants = [variant]

    offer = make_offer(
        product.id,
        noncompliant_origin.id,
        variant.id,
    )
    database = make_database(
        product,
        [eligible_origin, noncompliant_origin],
        [offer],
    )

    with pytest.raises(ProductPublicationError, match="direct_fulfillment"):
        publish_product(database, product.id, NOW)

    database.flush.assert_not_called()


def test_publication_requires_offer_for_each_active_direct_variant():
    product = make_product()
    origin = make_origin()
    first_variant = make_variant()
    second_variant = make_variant()
    product.variants = [first_variant, second_variant]

    first_offer = make_offer(
        product.id,
        origin.id,
        first_variant.id,
    )
    database = make_database(product, [origin], [first_offer])

    with pytest.raises(ProductPublicationError, match="direct_fulfillment"):
        publish_product(database, product.id, NOW)

    database.flush.assert_not_called()


def test_own_stock_variant_does_not_require_supplier_offer():
    product = make_product()
    origin = make_origin()
    product.variants = [make_variant(fulfillment_mode="OWN_STOCK")]
    database = make_database(product, [origin])

    result = publish_product(database, product.id, NOW)

    assert result.status == "published"
    database.flush.assert_called_once()
