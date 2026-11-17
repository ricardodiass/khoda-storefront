"""Transactional synchronization of external suppliers and variant offers."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.catalog.integration_product_schemas import ProductSyncPayload
from app.modules.catalog.integration_sync import CatalogSyncError
from app.modules.catalog.models import (
    Product,
    ProductVariant,
    ProductVariantExternalIdentity,
)
from app.modules.integration_auth.models import IntegrationClient
from app.modules.supplier_compliance.models import (
    ProductSupplier,
    ProductSupplierExternalIdentity,
    ProductVariantOffer,
    ProductVariantOfferExternalIdentity,
    Supplier,
    SupplierExternalIdentity,
)


def _resolve_supplier(
    session: Session,
    client: IntegrationClient,
    source_id: str,
) -> Supplier:
    identity = session.scalar(
        select(SupplierExternalIdentity)
        .where(
            SupplierExternalIdentity.source_system == client.code,
            SupplierExternalIdentity.source_id == source_id,
        )
        .with_for_update()
    )

    if identity is None:
        raise CatalogSyncError(
            "external_supplier_not_mapped",
            "O fornecedor ainda não possui mapeamento externo para esta origem.",
            "product.supplier_relationships.supplier.source_id",
        )

    supplier = session.get(Supplier, identity.supplier_id)

    if supplier is None:
        raise RuntimeError(
            "A identidade externa aponta para fornecedor inexistente."
        )

    # A integração não cria, aprova, suspende ou altera o cadastro do fornecedor.
    return supplier


def _load_or_create_product_supplier(
    session: Session,
    client: IntegrationClient,
    product: Product,
    supplier: Supplier,
    relationship,
) -> ProductSupplier:
    identity = session.scalar(
        select(ProductSupplierExternalIdentity)
        .where(
            ProductSupplierExternalIdentity.source_system == client.code,
            ProductSupplierExternalIdentity.source_id == relationship.source_id,
        )
        .with_for_update()
    )

    if identity is not None:
        link = session.get(ProductSupplier, identity.product_supplier_id)

        if link is None:
            raise RuntimeError(
                "A identidade externa aponta para vínculo inexistente."
            )

        if link.product_id != product.id or link.supplier_id != supplier.id:
            raise CatalogSyncError(
                "external_product_supplier_identity_conflict",
                "A identidade externa do vínculo pertence a outro produto "
                "ou fornecedor.",
                "product.supplier_relationships.source_id",
            )

    else:
        link = session.scalar(
            select(ProductSupplier)
            .where(
                ProductSupplier.product_id == product.id,
                ProductSupplier.supplier_id == supplier.id,
            )
            .with_for_update()
        )

        if link is not None:
            existing_identity = session.scalar(
                select(ProductSupplierExternalIdentity).where(
                    ProductSupplierExternalIdentity.source_system == client.code,
                    ProductSupplierExternalIdentity.product_supplier_id == link.id,
                )
            )

            if existing_identity is not None:
                raise CatalogSyncError(
                    "external_product_supplier_identity_conflict",
                    "O vínculo já possui outra identidade externa nesta origem.",
                    "product.supplier_relationships.source_id",
                )

        else:
            link = ProductSupplier(
                product_id=product.id,
                supplier_id=supplier.id,
                created_by_user_id=None,
                created_by_integration_client_id=client.id,
            )
            session.add(link)
            session.flush()

        session.add(
            ProductSupplierExternalIdentity(
                product_supplier_id=link.id,
                source_system=client.code,
                source_id=relationship.source_id,
            )
        )
        session.flush()

    link.is_active = relationship.is_active
    session.flush()

    return link


def _resolve_variant(
    session: Session,
    client: IntegrationClient,
    product: Product,
    source_id: str,
) -> ProductVariant:
    identity = session.scalar(
        select(ProductVariantExternalIdentity)
        .where(
            ProductVariantExternalIdentity.source_system == client.code,
            ProductVariantExternalIdentity.source_id == source_id,
        )
        .with_for_update()
    )

    if identity is None:
        raise CatalogSyncError(
            "external_variant_not_mapped",
            "A variante ainda não possui identidade externa sincronizada.",
            "product.supplier_relationships.variant_offers.variant_source_id",
        )

    variant = session.get(ProductVariant, identity.variant_id)

    if variant is None:
        raise RuntimeError(
            "A identidade externa aponta para variante inexistente."
        )

    if variant.product_id != product.id:
        raise CatalogSyncError(
            "external_variant_identity_conflict",
            "A identidade externa da variante pertence a outro produto.",
            "product.supplier_relationships.variant_offers.variant_source_id",
        )

    return variant


def _validate_offer_removals(
    session: Session,
    client: IntegrationClient,
    link: ProductSupplier,
    incoming_offer_ids: set[str],
) -> None:
    existing_offer_ids = set(
        session.scalars(
            select(ProductVariantOfferExternalIdentity.source_id)
            .join(
                ProductVariantOffer,
                ProductVariantOffer.id
                == ProductVariantOfferExternalIdentity.offer_id,
            )
            .where(
                ProductVariantOffer.product_supplier_id == link.id,
                ProductVariantOfferExternalIdentity.source_system == client.code,
            )
            .with_for_update()
        ).all()
    )

    missing_ids = existing_offer_ids - incoming_offer_ids

    if missing_ids:
        raise CatalogSyncError(
            "supplier_offer_removal_requires_explicit_deactivation",
            (
                "O snapshot omitiu ofertas já sincronizadas. "
                "Mantenha-as no snapshot e envie is_active=false para desativá-las."
            ),
            "product.supplier_relationships.variant_offers",
        )


def _sync_offer(
    session: Session,
    client: IntegrationClient,
    product: Product,
    link: ProductSupplier,
    item,
) -> None:
    variant = _resolve_variant(
        session,
        client,
        product,
        item.variant_source_id,
    )

    if (
        item.is_active
        and item.offer_type == "direct_fulfillment"
        and variant.fulfillment_mode != "SUPPLIER_DIRECT"
    ):
        raise CatalogSyncError(
            "offer_fulfillment_mode_conflict",
            "direct_fulfillment exige variante SUPPLIER_DIRECT.",
            "product.supplier_relationships.variant_offers.offer_type",
        )

    if (
        item.is_active
        and item.offer_type == "replenishment"
        and variant.fulfillment_mode != "OWN_STOCK"
    ):
        raise CatalogSyncError(
            "offer_fulfillment_mode_conflict",
            "replenishment exige variante OWN_STOCK.",
            "product.supplier_relationships.variant_offers.offer_type",
        )

    identity = session.scalar(
        select(ProductVariantOfferExternalIdentity)
        .where(
            ProductVariantOfferExternalIdentity.source_system == client.code,
            ProductVariantOfferExternalIdentity.source_id == item.offer_source_id,
        )
        .with_for_update()
    )

    if identity is not None:
        offer = session.get(ProductVariantOffer, identity.offer_id)

        if offer is None:
            raise RuntimeError(
                "A identidade externa aponta para oferta inexistente."
            )

        if (
            offer.product_id != product.id
            or offer.product_supplier_id != link.id
            or offer.variant_id != variant.id
        ):
            raise CatalogSyncError(
                "external_supplier_offer_identity_conflict",
                "A identidade externa da oferta pertence a outro vínculo, "
                "produto ou variante.",
                "product.supplier_relationships.variant_offers.offer_source_id",
            )

    else:
        offer = ProductVariantOffer(
            product_id=product.id,
            product_supplier_id=link.id,
            variant_id=variant.id,
            offer_type=item.offer_type,
            supplier_sku=item.supplier_sku,
            lead_time_days=item.lead_time_days,
            is_active=item.is_active,
        )
        session.add(offer)
        session.flush()

        session.add(
            ProductVariantOfferExternalIdentity(
                offer_id=offer.id,
                source_system=client.code,
                source_id=item.offer_source_id,
            )
        )

    offer.offer_type = item.offer_type
    offer.supplier_sku = item.supplier_sku
    offer.lead_time_days = item.lead_time_days
    offer.is_active = item.is_active

    session.flush()


def sync_supplier_relationships(
    session: Session,
    client: IntegrationClient,
    product: Product,
    payload: ProductSyncPayload,
) -> None:
    """Synchronize supplier links and offers without changing compliance."""
    relationships = payload.product.supplier_relationships
    incoming_link_ids = {item.source_id for item in relationships}

    existing_links = session.scalars(
        select(ProductSupplierExternalIdentity)
        .join(
            ProductSupplier,
            ProductSupplier.id
            == ProductSupplierExternalIdentity.product_supplier_id,
        )
        .where(
            ProductSupplier.product_id == product.id,
            ProductSupplierExternalIdentity.source_system == client.code,
        )
        .with_for_update()
    ).all()

    missing_link_ids = {
        identity.source_id for identity in existing_links
    } - incoming_link_ids

    if missing_link_ids:
        raise CatalogSyncError(
            "supplier_link_removal_requires_explicit_deactivation",
            (
                "O snapshot omitiu vínculos de fornecedores já sincronizados. "
                "Mantenha-os e envie is_active=false para desativá-los."
            ),
            "product.supplier_relationships",
        )

    for relationship in relationships:
        supplier = _resolve_supplier(
            session,
            client,
            relationship.supplier.source_id,
        )

        link = _load_or_create_product_supplier(
            session,
            client,
            product,
            supplier,
            relationship,
        )

        incoming_offer_ids = {
            item.offer_source_id for item in relationship.variant_offers
        }

        _validate_offer_removals(
            session,
            client,
            link,
            incoming_offer_ids,
        )

        for item in relationship.variant_offers:
            _sync_offer(
                session,
                client,
                product,
                link,
                item,
            )

    session.flush()
