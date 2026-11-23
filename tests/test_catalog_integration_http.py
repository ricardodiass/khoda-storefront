import asyncio
from datetime import UTC, datetime
from decimal import Decimal

import httpx
import pytest
from fastapi import FastAPI
from pydantic import SecretStr
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.config import Settings
from app.core.database import Base, get_db
from app.modules.catalog.integration_error_handlers import (
    register_integration_error_handlers,
)
from app.modules.catalog.integration_routes import router
from app.modules.integration_auth import dependencies as auth_dependencies
from app.modules.integration_auth.models import IntegrationClient
from app.modules.integration_auth.services import issue_credential


class LocalClient:
    def __init__(self, app):
        self.app = app

    def request(self, method, path, **kwargs):
        async def send():
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=self.app),
                base_url="http://test",
            ) as client:
                return await client.request(method, path, **kwargs)

        return asyncio.run(send())

    def put(self, path, **kwargs):
        return self.request("PUT", path, **kwargs)


@pytest.fixture
def integration_http(monkeypatch):
    from app.modules.supplier_compliance.models import ProductSupplier

    assert ProductSupplier.__tablename__ == "product_suppliers"

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    def configure_sqlite_connection(connection, _):
        # Disable sqlite3 legacy transaction control.
        connection.isolation_level = None

        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    event.listen(
        engine,
        "connect",
        configure_sqlite_connection,
    )
    event.listen(
        engine,
        "begin",
        lambda connection: connection.exec_driver_sql("BEGIN"),
    )


    required = {
        "integration_clients",
        "integration_credentials",
        "integration_credential_scopes",
        "integration_sequence_cursors",
        "integration_idempotency_records",
        "integration_operations",
        "brands",
        "brand_external_identities",
        "categories",
        "category_external_identities",
        "products",
        "product_external_identities",
        "product_variants",
        "product_variant_external_identities",
        "product_images",
        "users",
        "suppliers",
        "product_suppliers",
        "supplier_external_identities",
        "product_supplier_external_identities",
        "product_variant_offers",
        "product_variant_offer_external_identities",
    }
    tables = [
        table
        for table in Base.metadata.sorted_tables
        if table.name in required
    ]
    Base.metadata.create_all(engine, tables=tables)

    settings = Settings(
        _env_file=None,
        csrf_secret_key=SecretStr(
            "test-csrf-secret-key-with-more-than-32-characters"
        ),
        postgres_password=SecretStr("local-test-password"),
        m2m_pepper_keys={"v1": SecretStr("0123456789abcdef" * 4)},
        m2m_current_pepper_version="v1",
    )
    monkeypatch.setattr(auth_dependencies, "settings", settings)

    app = FastAPI()
    register_integration_error_handlers(app)
    app.include_router(router)

    def override_db():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_db] = override_db

    now = datetime.now(UTC)
    with Session(engine) as session:
        client = IntegrationClient(code="khoda-admin", name="Khoda Administrativo")
        session.add(client)
        session.flush()
        issued = issue_credential(
            session,
            client,
            ["catalog:sync"],
            settings=settings,
            now=now,
        )
        token = issued.token
        session.commit()

    test_client = LocalClient(app)
    test_client.engine = engine

    try:
        yield test_client, token
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def headers(token, key="request-1"):
    return {
        "Authorization": f"Bearer {token}",
        "Idempotency-Key": key,
    }


def brand_payload(sequence=1, **overrides):
    payload = {
        "schema_version": "1.0",
        "operation": "catalog_sync",
        "brand_sequence": sequence,
        "name": "Nike",
        "slug": "nike",
        "is_active": True,
    }
    payload.update(overrides)
    return payload


def category_payload(sequence=1, **overrides):
    payload = {
        "schema_version": "1.0",
        "operation": "catalog_sync",
        "category_sequence": sequence,
        "name": "Calçados",
        "description": None,
        "parent": None,
        "is_active": True,
    }
    payload.update(overrides)
    return payload


def test_brand_create_update_and_idempotent_replay(integration_http):
    client, token = integration_http
    path = "/api/integrations/v1/brands/brand:nike"

    first = client.put(
        path,
        headers=headers(token, "brand-create"),
        json=brand_payload(),
    )
    assert first.status_code == 201
    body = first.json()
    assert body["result"] == "synced"
    assert body["sequence"] == {"received": 1, "completed": 1}

    replay = client.put(
        path,
        headers=headers(token, "brand-create"),
        json=brand_payload(),
    )
    assert replay.status_code == 201
    assert replay.json() == body

    update = client.put(
        path,
        headers=headers(token, "brand-update"),
        json=brand_payload(2, name="Nike Brasil"),
    )
    assert update.status_code == 200
    assert update.json()["storefront"]["slug"] == "nike"


def test_brand_rejects_reused_key_with_different_payload(integration_http):
    client, token = integration_http
    path = "/api/integrations/v1/brands/brand:nike"

    client.put(
        path,
        headers=headers(token, "same-key"),
        json=brand_payload(),
    )
    response = client.put(
        path,
        headers=headers(token, "same-key"),
        json=brand_payload(name="Outra marca"),
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "idempotency_key_reused"


def test_brand_sequence_gap_does_not_consume_sequence(integration_http):
    client, token = integration_http
    response = client.put(
        "/api/integrations/v1/brands/brand:nike",
        headers=headers(token, "gap"),
        json=brand_payload(2),
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "sequence_gap"

    accepted = client.put(
        "/api/integrations/v1/brands/brand:nike",
        headers=headers(token, "first"),
        json=brand_payload(1),
    )
    assert accepted.status_code == 201, accepted.json()


def test_category_generates_slug_and_resolves_parent(integration_http):
    client, token = integration_http

    parent = client.put(
        "/api/integrations/v1/categories/category:12",
        headers=headers(token, "parent"),
        json=category_payload(name="Calçados"),
    )
    assert parent.status_code == 201
    assert parent.json()["storefront"]["slug"] == "calcados"

    child = client.put(
        "/api/integrations/v1/categories/category:13",
        headers=headers(token, "child"),
        json=category_payload(
            name="Tênis Esportivos",
            parent={"source_id": "category:12"},
        ),
    )
    assert child.status_code == 201
    assert child.json()["storefront"]["slug"] == "tenis-esportivos"


def test_category_update_preserves_existing_slug(integration_http):
    client, token = integration_http
    path = "/api/integrations/v1/categories/category:12"

    created = client.put(
        path,
        headers=headers(token, "category-create"),
        json=category_payload(name="Calçados"),
    )
    assert created.status_code == 201

    updated = client.put(
        path,
        headers=headers(token, "category-update"),
        json=category_payload(2, name="Calçados e botas"),
    )
    assert updated.status_code == 200
    assert updated.json()["storefront"]["slug"] == "calcados"


def test_category_rejects_unmapped_parent(integration_http):
    client, token = integration_http
    response = client.put(
        "/api/integrations/v1/categories/category:13",
        headers=headers(token, "unmapped-parent"),
        json=category_payload(parent={"source_id": "category:missing"}),
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "external_category_not_mapped"


def test_missing_idempotency_key_is_rejected(integration_http):
    client, token = integration_http
    response = client.put(
        "/api/integrations/v1/brands/brand:nike",
        headers={"Authorization": f"Bearer {token}"},
        json=brand_payload(),
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "idempotency_key_required"


def test_invalid_credentials_are_rejected(integration_http):
    client, _ = integration_http
    response = client.put(
        "/api/integrations/v1/brands/brand:nike",
        headers=headers("invalid-token"),
        json=brand_payload(),
    )

    assert response.status_code == 401
    body = response.json()
    assert body["error"]["code"] == "integration_unauthorized"
    assert body["error"]["message"] == "Credenciais de integração inválidas."
    assert body["request_id"]
    assert response.headers["www-authenticate"] == "Bearer"


def prepare_product_catalog(client, token):
    brand = client.put(
        "/api/integrations/v1/brands/brand:khoda-01",
        headers=headers(token, "product-brand"),
        json=brand_payload(name="Khoda", slug="khoda"),
    )
    category = client.put(
        "/api/integrations/v1/categories/category:42",
        headers=headers(token, "product-category"),
        json=category_payload(name="Tênis"),
    )
    assert brand.status_code == 201
    assert category.status_code == 201


def make_product_document(**overrides):
    document = {
        "name": "Tênis de exemplo",
        "short_description": "Descrição curta",
        "description": "Descrição completa",
        "brand": {"source_id": "brand:khoda-01"},
        "category": {"source_id": "category:42"},
        "supplier_relationships": [],
        "variants": [
            {
                "source_id": "variant:456",
                "sku": "TENIS-38-PRETO",
                "size": {"system": "BR", "value": "38"},
                "color": "Preto",
                "fulfillment_mode": "OWN_STOCK",
                "price": {"amount": "299.90", "currency": "BRL"},
                "compare_at_price": None,
                "is_active": True,
            }
        ],
        "images": [],
    }
    document.update(overrides)
    return document


def make_product_command(
    *,
    sequence=1,
    revision=1,
    document=None,
    source_id="product:123",
):
    from app.modules.catalog.snapshot_hash import hash_product_snapshot

    product = document or make_product_document()
    return {
        "schema_version": "1.0",
        "snapshot_hash_version": "khoda-product-snapshot-v1",
        "operation": "catalog_sync",
        "product_sequence": sequence,
        "snapshot_sha256": hash_product_snapshot(product),
        "source": {
            "product_id": source_id,
            "revision": revision,
            "updated_at": "2026-11-16T18:00:00Z",
        },
        "product": product,
    }


def test_product_create_update_and_idempotent_replay(integration_http):
    from sqlalchemy import select
    from sqlalchemy.orm import Session

    from app.modules.catalog.models import (
        Product,
        ProductExternalIdentity,
        ProductVariant,
        ProductVariantExternalIdentity,
    )

    client, token = integration_http
    prepare_product_catalog(client, token)
    path = "/api/integrations/v1/products/product:123"
    command = make_product_command()

    first = client.put(
        path,
        headers=headers(token, "product-create"),
        json=command,
    )
    assert first.status_code == 201
    body = first.json()
    assert body["result"] == "synced"
    assert body["storefront"]["slug"] == "tenis-de-exemplo"
    assert body["storefront"]["catalog_status"] == "draft"
    assert body["sequence"] == {"received": 1, "completed": 1}

    replay = client.put(
        path,
        headers=headers(token, "product-create"),
        json=command,
    )
    assert replay.status_code == 201
    assert replay.json() == body

    updated_document = make_product_document(name="Tênis revisado")
    updated_document["variants"][0]["price"]["amount"] = "319.90"

    update = client.put(
        path,
        headers=headers(token, "product-update"),
        json=make_product_command(
            sequence=2,
            revision=2,
            document=updated_document,
        ),
    )
    assert update.status_code == 200
    assert update.json()["storefront"]["slug"] == "tenis-de-exemplo"
    assert update.json()["sequence"] == {"received": 2, "completed": 2}

    with Session(client.engine) as session:
        product = session.scalar(select(Product))
        identity = session.scalar(select(ProductExternalIdentity))
        variant = session.scalar(select(ProductVariant))
        variant_identity = session.scalar(
            select(ProductVariantExternalIdentity)
        )

        assert product.name == "Tênis revisado"
        assert product.slug == "tenis-de-exemplo"
        assert identity.source_revision == 2
        assert len(identity.snapshot_sha256) == 64
        assert variant.price == Decimal("319.90")
        assert variant_identity.source_id == "variant:456"


def test_product_hash_mismatch_does_not_consume_sequence(integration_http):
    client, token = integration_http
    prepare_product_catalog(client, token)
    path = "/api/integrations/v1/products/product:123"

    invalid = make_product_command()
    invalid["snapshot_sha256"] = "0" * 64

    response = client.put(
        path,
        headers=headers(token, "product-invalid-hash"),
        json=invalid,
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "snapshot_hash_mismatch"

    accepted = client.put(
        path,
        headers=headers(token, "product-valid-hash"),
        json=make_product_command(),
    )
    assert accepted.status_code == 201
    assert accepted.json()["sequence"]["completed"] == 1


def test_product_revision_conflict_rolls_back_sequence(integration_http):
    client, token = integration_http
    prepare_product_catalog(client, token)
    path = "/api/integrations/v1/products/product:123"

    original = make_product_document()
    created = client.put(
        path,
        headers=headers(token, "revision-create"),
        json=make_product_command(document=original),
    )
    assert created.status_code == 201

    changed = make_product_document(name="Conteúdo divergente")
    conflict = client.put(
        path,
        headers=headers(token, "revision-conflict"),
        json=make_product_command(
            sequence=2,
            revision=1,
            document=changed,
        ),
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "product_revision_conflict"

    replay_revision = client.put(
        path,
        headers=headers(token, "revision-unchanged"),
        json=make_product_command(
            sequence=2,
            revision=1,
            document=original,
        ),
    )
    assert replay_revision.status_code == 200
    assert replay_revision.json()["sequence"]["completed"] == 2


def test_product_variant_removal_requires_explicit_deactivation(integration_http):
    client, token = integration_http
    prepare_product_catalog(client, token)
    path = "/api/integrations/v1/products/product:123"

    created = client.put(
        path,
        headers=headers(token, "variant-create"),
        json=make_product_command(),
    )
    assert created.status_code == 201

    omitted = make_product_document(variants=[])
    rejected = client.put(
        path,
        headers=headers(token, "variant-omission"),
        json=make_product_command(
            sequence=2,
            revision=2,
            document=omitted,
        ),
    )
    assert rejected.status_code == 422
    assert (
        rejected.json()["error"]["code"]
        == "variant_removal_requires_explicit_deactivation"
    )

    deactivated = make_product_document()
    deactivated["variants"][0]["is_active"] = False

    accepted = client.put(
        path,
        headers=headers(token, "variant-deactivation"),
        json=make_product_command(
            sequence=2,
            revision=2,
            document=deactivated,
        ),
    )
    assert accepted.status_code == 200

    from sqlalchemy import select
    from sqlalchemy.orm import Session

    from app.modules.catalog.models import ProductVariant

    with Session(client.engine) as session:
        variant = session.scalar(select(ProductVariant))
        assert variant.is_active is False



def test_integration_pydantic_validation_uses_error_envelope(integration_http):
    client, token = integration_http
    invalid_payload = brand_payload(sequence=0)

    response = client.put(
        "/api/integrations/v1/brands/brand:nike",
        headers=headers(token, "invalid-schema"),
        json=invalid_payload,
    )

    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "validation_error"
    assert body["error"]["details"][0]["field"] == "brand_sequence"
    assert body["request_id"]


def test_integration_insufficient_scope_uses_error_envelope(integration_http):
    from sqlalchemy import select
    from sqlalchemy.orm import Session

    from app.modules.integration_auth import dependencies as auth_dependencies

    client, _ = integration_http

    with Session(client.engine) as session:
        integration_client = session.scalar(
            select(IntegrationClient).where(
                IntegrationClient.code == "khoda-admin"
            )
        )
        issued = issue_credential(
            session,
            integration_client,
            ["operations:read"],
            settings=auth_dependencies.settings,
        )
        session.commit()
        token = issued.token

    response = client.put(
        "/api/integrations/v1/brands/brand:nike",
        headers=headers(token, "insufficient-scope"),
        json=brand_payload(),
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "insufficient_scope"


def test_public_http_errors_keep_fastapi_default_format(integration_http):
    from fastapi import HTTPException

    client, _ = integration_http

    def public_error():
        raise HTTPException(status_code=418, detail="Erro público")

    client.app.add_api_route("/public-test-error", public_error)

    response = client.request("GET", "/public-test-error")

    assert response.status_code == 418
    assert response.json() == {"detail": "Erro público"}



def test_integration_auth_unavailable_uses_error_envelope(
    integration_http,
    monkeypatch,
):
    from app.modules.integration_auth import dependencies as auth_dependencies

    client, token = integration_http

    def unavailable(*args, **kwargs):
        raise auth_dependencies.M2MConfigurationError("test unavailable")

    monkeypatch.setattr(auth_dependencies, "verify_credential", unavailable)

    response = client.put(
        "/api/integrations/v1/brands/brand:nike",
        headers=headers(token, "auth-unavailable"),
        json=brand_payload(),
    )

    assert response.status_code == 503
    body = response.json()
    assert body["error"]["code"] == "integration_auth_unavailable"
    assert body["error"]["retryable"] is True
    assert body["request_id"]



def test_updating_published_product_returns_it_to_under_review(integration_http):
    from sqlalchemy import select
    from sqlalchemy.orm import Session

    from app.modules.catalog.models import Product

    client, token = integration_http
    prepare_product_catalog(client, token)
    path = "/api/integrations/v1/products/product:123"

    created = client.put(
        path,
        headers=headers(token, "published-product-create"),
        json=make_product_command(),
    )
    assert created.status_code == 201

    with Session(client.engine) as session:
        product = session.scalar(select(Product))
        product.status = "published"
        session.commit()

    changed_document = make_product_document(name="Tênis atualizado")
    updated = client.put(
        path,
        headers=headers(token, "published-product-update"),
        json=make_product_command(
            sequence=2,
            revision=2,
            document=changed_document,
        ),
    )

    assert updated.status_code == 200
    assert updated.json()["storefront"]["catalog_status"] == "under_review"

    with Session(client.engine) as session:
        product = session.scalar(select(Product))
        assert product.status == "under_review"


def register_supplier_mapping(
    client,
    source_id="supplier:77",
    status="pending_review",
):
    from sqlalchemy.orm import Session

    from app.modules.authentication.models import User
    from app.modules.supplier_compliance.models import (
        Supplier,
        SupplierExternalIdentity,
    )

    with Session(client.engine) as session:
        integration_client = session.scalar(
            select(IntegrationClient).where(
                IntegrationClient.code == "khoda-admin"
            )
        )

        user = User(
            full_name="Responsável local de fornecedores",
            email="supplier-owner@example.test",
            password_hash="test-only-password-hash",
        )
        session.add(user)
        session.flush()

        supplier = Supplier(
            legal_name="Fornecedor de testes",
            status=status,
            created_by_user_id=user.id,
        )
        session.add(supplier)
        session.flush()

        session.add(
            SupplierExternalIdentity(
                supplier_id=supplier.id,
                source_system=integration_client.code,
                source_id=source_id,
            )
        )
        session.commit()

        return supplier.id


def make_supplier_direct_document():
    document = make_product_document()

    document["variants"][0]["fulfillment_mode"] = "SUPPLIER_DIRECT"

    document["supplier_relationships"] = [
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
    ]

    return document


def test_product_sync_creates_audited_supplier_link_and_offer(
    integration_http,
):
    from sqlalchemy import select
    from sqlalchemy.orm import Session

    from app.modules.catalog.models import Product, ProductVariant
    from app.modules.supplier_compliance.models import (
        ProductSupplier,
        ProductSupplierExternalIdentity,
        ProductVariantOffer,
        ProductVariantOfferExternalIdentity,
        Supplier,
    )

    client, token = integration_http
    prepare_product_catalog(client, token)

    register_supplier_mapping(client)

    command = make_product_command(
        document=make_supplier_direct_document(),
    )

    response = client.put(
        "/api/integrations/v1/products/product:123",
        headers=headers(token, "supplier-direct-create"),
        json=command,
    )

    assert response.status_code == 201
    assert response.json()["result"] == "synced"

    with Session(client.engine) as session:
        integration_client = session.scalar(
            select(IntegrationClient).where(
                IntegrationClient.code == "khoda-admin"
            )
        )
        product = session.scalar(select(Product))
        variant = session.scalar(select(ProductVariant))
        supplier = session.scalar(select(Supplier))
        link = session.scalar(select(ProductSupplier))
        link_identity = session.scalar(
            select(ProductSupplierExternalIdentity)
        )
        offer = session.scalar(select(ProductVariantOffer))
        offer_identity = session.scalar(
            select(ProductVariantOfferExternalIdentity)
        )

        assert product.id == link.product_id
        assert supplier.status == "pending_review"

        assert link.supplier_id == supplier.id
        assert link.is_active is True
        assert link.created_by_user_id is None
        assert link.created_by_integration_client_id == integration_client.id

        assert link_identity.source_id == "product-supplier:123:77"
        assert link_identity.source_system == "khoda-admin"

        assert offer.product_id == product.id
        assert offer.product_supplier_id == link.id
        assert offer.variant_id == variant.id
        assert offer.offer_type == "direct_fulfillment"
        assert offer.supplier_sku == "REF-ABC-38"
        assert offer.lead_time_days == 5
        assert offer.is_active is True

        assert offer_identity.source_id == "supplier-offer:456:77"


def test_unmapped_supplier_rolls_back_and_allows_same_key_retry(
    integration_http,
):
    client, token = integration_http
    prepare_product_catalog(client, token)

    command = make_product_command(
        document=make_supplier_direct_document(),
    )
    request_headers = headers(token, "unmapped-supplier-retry")
    path = "/api/integrations/v1/products/product:123"

    rejected = client.put(
        path,
        headers=request_headers,
        json=command,
    )

    assert rejected.status_code == 422
    assert (
        rejected.json()["error"]["code"]
        == "external_supplier_not_mapped"
    )

    from sqlalchemy import func, select
    from sqlalchemy.orm import Session

    from app.modules.catalog.models import Product, ProductExternalIdentity

    with Session(client.engine) as session:
        assert session.scalar(select(func.count()).select_from(Product)) == 0
        assert (
            session.scalar(
                select(func.count()).select_from(ProductExternalIdentity)
            )
            == 0
        )

    register_supplier_mapping(client)

    accepted = client.put(
        path,
        headers=request_headers,
        json=command,
    )

    assert accepted.status_code == 201, accepted.json()
    assert accepted.json()["sequence"]["completed"] == 1


def test_supplier_sync_does_not_approve_supplier(integration_http):
    from sqlalchemy.orm import Session

    from app.modules.supplier_compliance.models import Supplier

    client, token = integration_http
    prepare_product_catalog(client, token)

    supplier_id = register_supplier_mapping(
        client,
        status="pending_review",
    )

    response = client.put(
        "/api/integrations/v1/products/product:123",
        headers=headers(token, "pending-supplier-sync"),
        json=make_product_command(
            document=make_supplier_direct_document(),
        ),
    )

    assert response.status_code == 201

    with Session(client.engine) as session:
        supplier = session.get(Supplier, supplier_id)
        assert supplier.status == "pending_review"


def test_supplier_offer_update_preserves_external_identity(integration_http):
    from sqlalchemy import select
    from sqlalchemy.orm import Session

    from app.modules.supplier_compliance.models import (
        ProductVariantOffer,
        ProductVariantOfferExternalIdentity,
    )

    client, token = integration_http
    prepare_product_catalog(client, token)
    register_supplier_mapping(client)

    path = "/api/integrations/v1/products/product:123"

    created = client.put(
        path,
        headers=headers(token, "offer-create"),
        json=make_product_command(
            document=make_supplier_direct_document(),
        ),
    )
    assert created.status_code == 201

    with Session(client.engine) as session:
        original_offer = session.scalar(select(ProductVariantOffer))
        original_identity = session.scalar(
            select(ProductVariantOfferExternalIdentity)
        )
        original_offer_id = original_offer.id
        original_identity_id = original_identity.id

    updated_document = make_supplier_direct_document()
    updated_document["supplier_relationships"][0]["variant_offers"][0][
        "supplier_sku"
    ] = "REF-ABC-38-V2"
    updated_document["supplier_relationships"][0]["variant_offers"][0][
        "lead_time_days"
    ] = 8

    updated = client.put(
        path,
        headers=headers(token, "offer-update"),
        json=make_product_command(
            sequence=2,
            revision=2,
            document=updated_document,
        ),
    )

    assert updated.status_code == 200

    with Session(client.engine) as session:
        offers = session.scalars(select(ProductVariantOffer)).all()
        identity = session.scalar(
            select(ProductVariantOfferExternalIdentity)
        )

        assert len(offers) == 1
        assert offers[0].id == original_offer_id
        assert offers[0].supplier_sku == "REF-ABC-38-V2"
        assert offers[0].lead_time_days == 8
        assert identity.id == original_identity_id
        assert identity.source_id == "supplier-offer:456:77"


def test_omitted_supplier_offer_requires_explicit_deactivation(integration_http):
    from sqlalchemy import select
    from sqlalchemy.orm import Session

    from app.modules.supplier_compliance.models import (
        ProductVariantOffer,
        ProductVariantOfferExternalIdentity,
    )

    client, token = integration_http
    prepare_product_catalog(client, token)
    register_supplier_mapping(client)

    path = "/api/integrations/v1/products/product:123"

    created = client.put(
        path,
        headers=headers(token, "offer-removal-create"),
        json=make_product_command(
            document=make_supplier_direct_document(),
        ),
    )
    assert created.status_code == 201

    # Não permite remover uma oferta omitindo sua identidade do snapshot.
    omitted_document = make_supplier_direct_document()
    omitted_document["variants"][0]["is_active"] = False
    omitted_document["supplier_relationships"][0]["variant_offers"] = []

    request_headers = headers(token, "offer-removal-retry")

    rejected = client.put(
        path,
        headers=request_headers,
        json=make_product_command(
            sequence=2,
            revision=2,
            document=omitted_document,
        ),
    )

    assert rejected.status_code == 422
    assert (
        rejected.json()["error"]["code"]
        == "supplier_offer_removal_requires_explicit_deactivation"
    )

    # A mesma sequência e chave podem ser reutilizadas após o rollback.
    deactivated_document = make_supplier_direct_document()
    deactivated_document["variants"][0]["is_active"] = False
    deactivated_document["supplier_relationships"][0]["variant_offers"][0][
        "is_active"
    ] = False

    accepted = client.put(
        path,
        headers=request_headers,
        json=make_product_command(
            sequence=2,
            revision=2,
            document=deactivated_document,
        ),
    )

    assert accepted.status_code == 200

    with Session(client.engine) as session:
        offer = session.scalar(select(ProductVariantOffer))
        identity = session.scalar(
            select(ProductVariantOfferExternalIdentity)
        )

        assert offer.is_active is False
        assert identity.source_id == "supplier-offer:456:77"


def test_supplier_link_identity_cannot_be_reused_by_another_product(
    integration_http,
):
    from sqlalchemy import func, select
    from sqlalchemy.orm import Session

    from app.modules.catalog.models import Product
    from app.modules.supplier_compliance.models import ProductSupplier

    client, token = integration_http
    prepare_product_catalog(client, token)
    register_supplier_mapping(client)

    original = make_supplier_direct_document()

    created = client.put(
        "/api/integrations/v1/products/product:123",
        headers=headers(token, "link-identity-first"),
        json=make_product_command(document=original),
    )
    assert created.status_code == 201

    other = make_supplier_direct_document()
    other["name"] = "Outro tênis"
    other["variants"][0]["source_id"] = "variant:789"
    other["variants"][0]["sku"] = "TENIS-39-PRETO"
    other["variants"][0]["size"]["value"] = "39"
    other["supplier_relationships"][0]["variant_offers"][0][
        "variant_source_id"
    ] = "variant:789"
    other["supplier_relationships"][0]["variant_offers"][0][
        "offer_source_id"
    ] = "supplier-offer:789:77"

    # Reutiliza indevidamente a identidade do vínculo do primeiro produto.
    response = client.put(
        "/api/integrations/v1/products/product:456",
        headers=headers(token, "link-identity-conflict"),
        json=make_product_command(
            source_id="product:456",
            document=other,
        ),
    )

    assert response.status_code == 422
    assert (
        response.json()["error"]["code"]
        == "external_product_supplier_identity_conflict"
    )

    with Session(client.engine) as session:
        assert session.scalar(select(func.count()).select_from(Product)) == 1
        assert (
            session.scalar(select(func.count()).select_from(ProductSupplier))
            == 1
        )


def test_supplier_offer_identity_cannot_be_reused_by_another_product(
    integration_http,
):
    from sqlalchemy import func, select
    from sqlalchemy.orm import Session

    from app.modules.catalog.models import Product
    from app.modules.supplier_compliance.models import (
        ProductSupplier,
        ProductVariantOffer,
    )

    client, token = integration_http
    prepare_product_catalog(client, token)
    register_supplier_mapping(client)

    created = client.put(
        "/api/integrations/v1/products/product:123",
        headers=headers(token, "offer-identity-first"),
        json=make_product_command(
            document=make_supplier_direct_document(),
        ),
    )
    assert created.status_code == 201

    other = make_supplier_direct_document()
    other["name"] = "Outro tênis"
    other["variants"][0]["source_id"] = "variant:789"
    other["variants"][0]["sku"] = "TENIS-39-PRETO"
    other["variants"][0]["size"]["value"] = "39"

    relationship = other["supplier_relationships"][0]
    relationship["source_id"] = "product-supplier:456:77"
    relationship["variant_offers"][0]["variant_source_id"] = "variant:789"

    # Novo vínculo, mas identidade de oferta pertencente ao primeiro produto.
    response = client.put(
        "/api/integrations/v1/products/product:456",
        headers=headers(token, "offer-identity-conflict"),
        json=make_product_command(
            source_id="product:456",
            document=other,
        ),
    )

    assert response.status_code == 422
    assert (
        response.json()["error"]["code"]
        == "external_supplier_offer_identity_conflict"
    )

    with Session(client.engine) as session:
        assert session.scalar(select(func.count()).select_from(Product)) == 1
        assert (
            session.scalar(select(func.count()).select_from(ProductSupplier))
            == 1
        )
        assert (
            session.scalar(select(func.count()).select_from(ProductVariantOffer))
            == 1
        )


def test_database_rejects_offer_linking_different_products(
    integration_http,
):
    from sqlalchemy import select
    from sqlalchemy.exc import IntegrityError
    from sqlalchemy.orm import Session

    from app.modules.catalog.models import (
        ProductExternalIdentity,
        ProductVariantExternalIdentity,
    )
    from app.modules.supplier_compliance.models import (
        ProductSupplier,
        ProductVariantOffer,
    )

    client, token = integration_http
    prepare_product_catalog(client, token)
    register_supplier_mapping(client)

    first = client.put(
        "/api/integrations/v1/products/product:123",
        headers=headers(token, "composite-fk-first"),
        json=make_product_command(
            document=make_supplier_direct_document(),
        ),
    )
    assert first.status_code == 201

    other = make_product_document(name="Produto de outra origem")
    other["variants"][0]["source_id"] = "variant:789"
    other["variants"][0]["sku"] = "TENIS-39-PRETO"
    other["variants"][0]["size"]["value"] = "39"

    second = client.put(
        "/api/integrations/v1/products/product:456",
        headers=headers(token, "composite-fk-second"),
        json=make_product_command(
            source_id="product:456",
            document=other,
        ),
    )
    assert second.status_code == 201

    with Session(client.engine) as session:
        first_product_identity = session.scalar(
            select(ProductExternalIdentity).where(
                ProductExternalIdentity.source_id == "product:123"
            )
        )
        other_variant_identity = session.scalar(
            select(ProductVariantExternalIdentity).where(
                ProductVariantExternalIdentity.source_id == "variant:789"
            )
        )
        link = session.scalar(select(ProductSupplier))

        # O vínculo pertence ao primeiro produto, mas a variante ao segundo.
        invalid_offer = ProductVariantOffer(
            product_id=first_product_identity.product_id,
            product_supplier_id=link.id,
            variant_id=other_variant_identity.variant_id,
            offer_type="replenishment",
            is_active=True,
        )
        session.add(invalid_offer)

        with pytest.raises(IntegrityError):
            session.commit()

        session.rollback()


def test_supplier_direct_to_own_stock_preserves_offer_history(integration_http):
    from sqlalchemy import select
    from sqlalchemy.orm import Session

    from app.modules.catalog.models import ProductVariant
    from app.modules.supplier_compliance.models import (
        ProductVariantOffer,
        ProductVariantOfferExternalIdentity,
    )

    client, token = integration_http
    prepare_product_catalog(client, token)
    register_supplier_mapping(client)

    path = "/api/integrations/v1/products/product:123"
    initial_document = make_supplier_direct_document()

    created = client.put(
        path,
        headers=headers(token, "transition-direct-to-stock-create"),
        json=make_product_command(document=initial_document),
    )
    assert created.status_code == 201

    updated_document = make_supplier_direct_document()
    updated_document["variants"][0]["fulfillment_mode"] = "OWN_STOCK"

    old_offer = updated_document["supplier_relationships"][0]["variant_offers"][0]
    old_offer["is_active"] = False

    updated_document["supplier_relationships"][0]["variant_offers"].append(
        {
            "variant_source_id": "variant:456",
            "offer_source_id": "supplier-offer:456:77:replenishment",
            "offer_type": "replenishment",
            "is_active": True,
            "supplier_sku": "REF-ABC-38-STOCK",
            "lead_time_days": 2,
        }
    )

    updated = client.put(
        path,
        headers=headers(token, "transition-direct-to-stock-update"),
        json=make_product_command(
            sequence=2,
            revision=2,
            document=updated_document,
        ),
    )

    assert updated.status_code == 200, updated.json()

    with Session(client.engine) as session:
        variant = session.scalar(select(ProductVariant))
        rows = session.execute(
            select(ProductVariantOffer, ProductVariantOfferExternalIdentity)
            .join(
                ProductVariantOfferExternalIdentity,
                ProductVariantOfferExternalIdentity.offer_id
                == ProductVariantOffer.id,
            )
            .order_by(ProductVariantOffer.created_at)
        ).all()

        offers = {
            identity.source_id: offer
            for offer, identity in rows
        }

        assert variant.fulfillment_mode == "OWN_STOCK"
        assert len(offers) == 2

        old_direct = offers["supplier-offer:456:77"]
        new_replenishment = offers[
            "supplier-offer:456:77:replenishment"
        ]

        assert old_direct.offer_type == "direct_fulfillment"
        assert old_direct.is_active is False

        assert new_replenishment.offer_type == "replenishment"
        assert new_replenishment.is_active is True
        assert new_replenishment.variant_id == variant.id


def test_own_stock_to_supplier_direct_preserves_offer_history(integration_http):
    from sqlalchemy import select
    from sqlalchemy.orm import Session

    from app.modules.catalog.models import ProductVariant
    from app.modules.supplier_compliance.models import (
        ProductVariantOffer,
        ProductVariantOfferExternalIdentity,
    )

    client, token = integration_http
    prepare_product_catalog(client, token)
    register_supplier_mapping(client)

    path = "/api/integrations/v1/products/product:123"

    initial_document = make_supplier_direct_document()
    initial_document["variants"][0]["fulfillment_mode"] = "OWN_STOCK"
    initial_document["supplier_relationships"][0]["variant_offers"][0][
        "offer_type"
    ] = "replenishment"

    created = client.put(
        path,
        headers=headers(token, "transition-stock-to-direct-create"),
        json=make_product_command(document=initial_document),
    )
    assert created.status_code == 201, created.json()

    updated_document = make_supplier_direct_document()
    updated_document["variants"][0]["fulfillment_mode"] = "SUPPLIER_DIRECT"

    old_offer = updated_document["supplier_relationships"][0]["variant_offers"][0]
    old_offer["offer_type"] = "replenishment"
    old_offer["is_active"] = False

    updated_document["supplier_relationships"][0]["variant_offers"].append(
        {
            "variant_source_id": "variant:456",
            "offer_source_id": "supplier-offer:456:77:direct-v2",
            "offer_type": "direct_fulfillment",
            "is_active": True,
            "supplier_sku": "REF-ABC-38-DIRECT",
            "lead_time_days": 5,
        }
    )

    updated = client.put(
        path,
        headers=headers(token, "transition-stock-to-direct-update"),
        json=make_product_command(
            sequence=2,
            revision=2,
            document=updated_document,
        ),
    )

    assert updated.status_code == 200, updated.json()

    with Session(client.engine) as session:
        variant = session.scalar(select(ProductVariant))
        rows = session.execute(
            select(ProductVariantOffer, ProductVariantOfferExternalIdentity)
            .join(
                ProductVariantOfferExternalIdentity,
                ProductVariantOfferExternalIdentity.offer_id
                == ProductVariantOffer.id,
            )
        ).all()

        offers = {
            identity.source_id: offer
            for offer, identity in rows
        }

        assert variant.fulfillment_mode == "SUPPLIER_DIRECT"
        assert len(offers) == 2

        old_replenishment = offers["supplier-offer:456:77"]
        new_direct = offers["supplier-offer:456:77:direct-v2"]

        assert old_replenishment.offer_type == "replenishment"
        assert old_replenishment.is_active is False

        assert new_direct.offer_type == "direct_fulfillment"
        assert new_direct.is_active is True
        assert new_direct.variant_id == variant.id
