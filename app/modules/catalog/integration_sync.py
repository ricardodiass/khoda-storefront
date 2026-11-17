from __future__ import annotations

import re
import unicodedata
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.catalog.integration_schemas import (
    BrandSyncPayload,
    CategorySyncPayload,
)
from app.modules.catalog.models import (
    Brand,
    BrandExternalIdentity,
    Category,
    CategoryExternalIdentity,
)
from app.modules.integration_auth.models import IntegrationClient
from app.modules.integration_auth.operation_services import (
    claim_idempotency_record,
    complete_idempotency_record,
    reserve_sequence,
)


class CatalogSyncError(ValueError):
    def __init__(self, code: str, message: str, field: str | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field


def generate_category_slug(name: str) -> str:
    normalized = unicodedata.normalize("NFKD", name)
    ascii_name = normalized.encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_name.lower())
    slug = slug.strip("-")[:140].rstrip("-")

    if not slug:
        raise CatalogSyncError(
            "invalid_category_slug",
            "Não foi possível gerar um slug válido para a categoria.",
            "name",
        )

    return slug


def _validate_source_id(source_id: str) -> None:
    if not source_id or not source_id.strip() or source_id != source_id.strip():
        raise CatalogSyncError(
            "invalid_source_id",
            "O identificador externo é inválido.",
            "source_id",
        )


def _build_response(
    *,
    resource: str,
    source_id: str,
    local_id: str,
    slug: str,
    sequence: int,
    created: bool,
) -> dict:
    return {
        "source": {f"{resource}_id": source_id},
        "storefront": {
            f"{resource}_id": local_id,
            "slug": slug,
        },
        "result": "synced",
        "sequence": {
            "received": sequence,
            "completed": sequence,
        },
        "received_at": datetime.now(UTC).isoformat(),
    }


def _claim(
    session: Session,
    client: IntegrationClient,
    *,
    source_id: str,
    resource: str,
    sequence: int,
    key: str,
    payload: dict,
) -> tuple[bool, int | None, dict | list | None]:
    claim = claim_idempotency_record(
        session,
        client,
        key=key,
        method="PUT",
        path=(
            f"/api/integrations/v1/"
            f"{'brands' if resource == 'brand' else 'categories'}/{source_id}"
        ),
        payload=payload,
    )

    if claim.replay:
        return True, claim.record.response_status, claim.record.response_body

    reserve_sequence(
        session,
        client,
        entity_type=resource,
        source_id=source_id,
        sequence_number=sequence,
    )

    return False, None, None


def sync_brand(
    session: Session,
    client: IntegrationClient,
    source_id: str,
    payload: BrandSyncPayload,
    idempotency_key: str,
) -> tuple[int, dict]:
    _validate_source_id(source_id)

    try:
        replay, replay_status, replay_body = _claim(
            session,
            client,
            source_id=source_id,
            resource="brand",
            sequence=payload.brand_sequence,
            key=idempotency_key,
            payload=payload.model_dump(mode="json"),
        )

        if replay:
            return replay_status or 200, replay_body or {}

        identity = session.scalar(
            select(BrandExternalIdentity)
            .where(
                BrandExternalIdentity.source_system == client.code,
                BrandExternalIdentity.source_id == source_id,
            )
            .with_for_update()
        )

        created = identity is None

        if created:
            slug_owner = session.scalar(
                select(Brand).where(Brand.slug == payload.slug)
            )
            if slug_owner is not None:
                raise CatalogSyncError(
                    "brand_slug_conflict",
                    "O slug informado já pertence a outra marca.",
                    "slug",
                )

            brand = Brand(
                name=payload.name.strip(),
                slug=payload.slug,
                is_active=payload.is_active,
            )
            session.add(brand)
            session.flush()

            identity = BrandExternalIdentity(
                brand_id=brand.id,
                source_system=client.code,
                source_id=source_id,
            )
            session.add(identity)
            session.flush()
        else:
            brand = session.get(Brand, identity.brand_id)
            if brand is None:
                raise RuntimeError(
                    "A identidade externa aponta para marca inexistente."
                )

            if brand.slug != payload.slug:
                raise CatalogSyncError(
                    "brand_slug_change_not_supported",
                    (
                        "A alteração do slug de uma marca exige "
                        "uma política de migração de URL."
                    ),
                    "slug",
                )

            brand.name = payload.name.strip()
            brand.is_active = payload.is_active
            session.flush()

        response = _build_response(
            resource="brand",
            source_id=source_id,
            local_id=str(brand.id),
            slug=brand.slug,
            sequence=payload.brand_sequence,
            created=created,
        )

        record = session.scalar(
            select_record(client.id, idempotency_key)
        )
        complete_idempotency_record(
            record,
            response_status=201 if created else 200,
            response_body=response,
        )
        session.commit()

        return (201 if created else 200), response

    except Exception:
        session.rollback()
        raise


def _check_category_cycle(
    session: Session,
    category: Category,
    parent: Category | None,
) -> None:
    current = parent
    visited: set[str] = set()

    while current is not None:
        if current.id == category.id:
            raise CatalogSyncError(
                "category_hierarchy_cycle",
                "A alteração criaria um ciclo na hierarquia de categorias.",
                "parent",
            )

        if str(current.id) in visited:
            raise CatalogSyncError(
                "existing_category_hierarchy_cycle",
                "Foi detectado um ciclo na hierarquia já persistida.",
                "parent",
            )

        visited.add(str(current.id))
        current = (
            session.get(Category, current.parent_id)
            if current.parent_id is not None
            else None
        )


def sync_category(
    session: Session,
    client: IntegrationClient,
    source_id: str,
    payload: CategorySyncPayload,
    idempotency_key: str,
) -> tuple[int, dict]:
    _validate_source_id(source_id)

    try:
        replay, replay_status, replay_body = _claim(
            session,
            client,
            source_id=source_id,
            resource="category",
            sequence=payload.category_sequence,
            key=idempotency_key,
            payload=payload.model_dump(mode="json"),
        )

        if replay:
            return replay_status or 200, replay_body or {}

        identity = session.scalar(
            select(CategoryExternalIdentity)
            .where(
                CategoryExternalIdentity.source_system == client.code,
                CategoryExternalIdentity.source_id == source_id,
            )
            .with_for_update()
        )

        created = identity is None
        category = (
            None
            if created
            else session.get(Category, identity.category_id)
        )

        if not created and category is None:
            raise RuntimeError(
                "A identidade externa aponta para categoria inexistente."
            )

        parent = None
        if payload.parent is not None:
            parent_identity = session.scalar(
                select(CategoryExternalIdentity).where(
                    CategoryExternalIdentity.source_system == client.code,
                    CategoryExternalIdentity.source_id == payload.parent.source_id,
                )
            )

            if parent_identity is None:
                raise CatalogSyncError(
                    "external_category_not_mapped",
                    "A categoria pai ainda não foi sincronizada para esta origem.",
                    "parent",
                )

            parent = session.get(Category, parent_identity.category_id)
            if parent is None:
                raise RuntimeError(
                    "A identidade externa do pai aponta para categoria inexistente."
                )

            if payload.is_active and not parent.is_active:
                raise CatalogSyncError(
                    "inactive_category_parent",
                    "Uma categoria ativa não pode possuir pai inativo.",
                    "parent",
                )

        if category is not None:
            _check_category_cycle(session, category, parent)

            if not payload.is_active:
                active_child = session.scalar(
                    select(Category.id)
                    .where(
                        Category.parent_id == category.id,
                        Category.is_active.is_(True),
                    )
                    .limit(1)
                )
                if active_child is not None:
                    raise CatalogSyncError(
                        "category_has_active_children",
                        (
                            "Desative primeiro as categorias filhas "
                            "antes de desativar esta categoria."
                        ),
                        "is_active",
                    )

            category.name = payload.name.strip()
            category.description = payload.description
            category.parent_id = parent.id if parent else None
            category.is_active = payload.is_active

        else:
            slug = generate_category_slug(payload.name)

            slug_owner = session.scalar(
                select(Category).where(Category.slug == slug)
            )
            if slug_owner is not None:
                raise CatalogSyncError(
                    "category_slug_conflict",
                    "O slug gerado já pertence a outra categoria.",
                    "name",
                )

            category = Category(
                name=payload.name.strip(),
                slug=slug,
                description=payload.description,
                parent_id=parent.id if parent else None,
                is_active=payload.is_active,
            )
            session.add(category)
            session.flush()

            identity = CategoryExternalIdentity(
                category_id=category.id,
                source_system=client.code,
                source_id=source_id,
            )
            session.add(identity)

        session.flush()

        response = _build_response(
            resource="category",
            source_id=source_id,
            local_id=str(category.id),
            slug=category.slug,
            sequence=payload.category_sequence,
            created=created,
        )

        record = session.scalar(
            select_record(client.id, idempotency_key)
        )
        complete_idempotency_record(
            record,
            response_status=201 if created else 200,
            response_body=response,
        )
        session.commit()

        return (201 if created else 200), response

    except Exception:
        session.rollback()
        raise


def select_record(client_id, key):
    from app.modules.integration_auth.operations import IntegrationIdempotencyRecord

    return (
        select(IntegrationIdempotencyRecord)
        .where(
            IntegrationIdempotencyRecord.integration_client_id == client_id,
            IntegrationIdempotencyRecord.idempotency_key == key,
        )
    )
