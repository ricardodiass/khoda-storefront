import pytest
from pydantic import ValidationError

from app.modules.catalog.integration_product_schemas import (
    ProductSnapshotPayload,
)


def product_document():
    return {
        "name": "Tênis de exemplo",
        "short_description": "Descrição curta",
        "description": "Descrição completa",
        "brand": {"source_id": "brand:khoda-01"},
        "category": {"source_id": "category:42"},
        "supplier_relationships": [
            {
                "source_id": "product-supplier:123:77",
                "supplier": {"source_id": "supplier:77"},
                "is_active": True,
                "variant_offers": [
                    {
                        "variant_source_id": "variant:456",
                        "offer_source_id": "supplier-offer:456:77",
                        "offer_type": "direct_fulfillment",
                        "is_active": True,
                        "supplier_sku": "REF-ABC-38",
                        "lead_time_days": 5,
                    }
                ],
            }
        ],
        "variants": [
            {
                "source_id": "variant:456",
                "sku": "TENIS-38-PRETO",
                "size": {"system": "BR", "value": "38"},
                "color": "Preto",
                "fulfillment_mode": "SUPPLIER_DIRECT",
                "price": {"amount": "299.90", "currency": "BRL"},
                "compare_at_price": None,
                "is_active": True,
            }
        ],
        "images": [],
    }


def test_valid_direct_fulfillment_offer_is_accepted():
    payload = ProductSnapshotPayload.model_validate(product_document())

    assert len(payload.supplier_relationships) == 1
    assert payload.supplier_relationships[0].variant_offers[0].offer_type == (
        "direct_fulfillment"
    )


def test_supplier_direct_requires_active_direct_offer():
    document = product_document()
    document["supplier_relationships"][0]["variant_offers"][0]["is_active"] = False

    with pytest.raises(ValidationError, match="direct_fulfillment ativa"):
        ProductSnapshotPayload.model_validate(document)


def test_replenishment_cannot_serve_supplier_direct_variant():
    document = product_document()
    document["supplier_relationships"][0]["variant_offers"][0][
        "offer_type"
    ] = "replenishment"

    with pytest.raises(ValidationError, match="replenishment exige"):
        ProductSnapshotPayload.model_validate(document)


def test_direct_fulfillment_cannot_serve_own_stock_variant():
    document = product_document()
    document["variants"][0]["fulfillment_mode"] = "OWN_STOCK"

    with pytest.raises(ValidationError, match="direct_fulfillment exige"):
        ProductSnapshotPayload.model_validate(document)


def test_offer_must_reference_variant_in_snapshot():
    document = product_document()
    document["supplier_relationships"][0]["variant_offers"][0][
        "variant_source_id"
    ] = "variant:missing"

    with pytest.raises(ValidationError, match="variante ausente"):
        ProductSnapshotPayload.model_validate(document)


def test_duplicate_supplier_relationship_is_rejected():
    document = product_document()
    document["supplier_relationships"].append(
        document["supplier_relationships"][0].copy()
    )

    with pytest.raises(ValidationError, match="vínculo externo duplicado"):
        ProductSnapshotPayload.model_validate(document)


def test_active_offer_cannot_belong_to_inactive_relationship():
    document = product_document()
    document["supplier_relationships"][0]["is_active"] = False

    with pytest.raises(ValidationError, match="Vínculo inativo"):
        ProductSnapshotPayload.model_validate(document)


def test_supplier_relationship_rejects_untrimmed_external_id():
    document = product_document()
    document["supplier_relationships"][0]["supplier"]["source_id"] = " supplier:77"

    with pytest.raises(ValidationError, match="espaços externos"):
        ProductSnapshotPayload.model_validate(document)
