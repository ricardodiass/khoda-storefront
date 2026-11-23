from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, Header, Path
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.object_storage import ObjectStorageUnavailable
from app.modules.catalog.integration_product_schemas import (
    ProductSyncPayload,
)
from app.modules.catalog.integration_product_sync import sync_product
from app.modules.catalog.integration_schemas import (
    BrandSyncPayload,
    CategorySyncPayload,
)
from app.modules.catalog.integration_sync import (
    CatalogSyncError,
    sync_brand,
    sync_category,
)
from app.modules.integration_auth.dependencies import require_integration_scopes
from app.modules.integration_auth.models import IntegrationCredential
from app.modules.integration_auth.operation_services import (
    IdempotencyKeyReused,
    IdempotencyRequestInProgress,
    InvalidIdempotencyKey,
    SequenceConflict,
)

router = APIRouter(
    prefix="/api/integrations/v1",
    tags=["Integration"],
)

DatabaseDep = Annotated[Session, Depends(get_db)]
CredentialDep = Annotated[
    IntegrationCredential,
    Depends(require_integration_scopes("catalog:sync")),
]
SourceId = Annotated[str, Path(min_length=1, max_length=255)]
IdempotencyHeader = Annotated[
    str | None,
    Header(alias="Idempotency-Key"),
]


def error_response(
    status_code: int,
    code: str,
    message: str,
    *,
    retryable: bool = False,
    details: list[dict] | None = None,
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={
            "error": {
                "code": code,
                "message": message,
                "retryable": retryable,
                "details": details or [],
            },
            "request_id": str(uuid4()),
        },
    )


def _translate_error(error: Exception, resource: str) -> JSONResponse:
    sequence_field = f"{resource}_sequence"

    if isinstance(error, InvalidIdempotencyKey):
        return error_response(
            400,
            error.code,
            str(error),
        )

    if isinstance(error, IdempotencyKeyReused):
        return error_response(409, error.code, str(error))

    if isinstance(error, IdempotencyRequestInProgress):
        return error_response(
            409,
            error.code,
            str(error),
            retryable=True,
        )

    if isinstance(error, SequenceConflict):
        details = [
            {
                "field": sequence_field,
                "reason": error.code,
                "next_expected_sequence": error.next_expected_sequence,
            }
        ]
        if error.operation_id:
            details[0]["operation_id"] = str(error.operation_id)

        return error_response(
            409,
            error.code,
            "A sequência informada não pode ser processada neste momento.",
            retryable=error.code in {"sequence_gap", "sequence_in_progress"},
            details=details,
        )

    if isinstance(error, CatalogSyncError):
        conflicts = {
            "brand_slug_conflict",
            "brand_slug_change_not_supported",
            "category_slug_conflict",
            "category_has_active_children",
            "product_slug_conflict",
            "product_revision_conflict",
            "product_revision_without_change",
            "stale_product_revision",
            "variant_sku_conflict",
            "variant_combination_conflict",
            "external_variant_identity_conflict",
        }
        details = (
            [{"field": error.field, "reason": error.code}]
            if error.field
            else []
        )
        return error_response(
            409 if error.code in conflicts else 422,
            error.code,
            error.message,
            details=details,
        )

    if isinstance(error, IntegrityError):
        return error_response(
            409,
            "catalog_conflict",
            "O registro conflita com uma restrição do catálogo.",
        )

    raise error


def _require_idempotency_key(value: str | None) -> str | JSONResponse:
    if value is None:
        return error_response(
            400,
            "idempotency_key_required",
            "O cabeçalho Idempotency-Key é obrigatório.",
        )
    return value


@router.put("/brands/{source_brand_id}")
def put_brand(
    source_brand_id: SourceId,
    payload: BrandSyncPayload,
    database: DatabaseDep,
    credential: CredentialDep,
    idempotency_key: IdempotencyHeader = None,
):
    key = _require_idempotency_key(idempotency_key)
    if isinstance(key, JSONResponse):
        return key

    try:
        response_status, body = sync_brand(
            database,
            credential.integration_client,
            source_brand_id,
            payload,
            key,
        )
        return JSONResponse(status_code=response_status, content=body)
    except (
        InvalidIdempotencyKey,
        IdempotencyKeyReused,
        IdempotencyRequestInProgress,
        SequenceConflict,
        CatalogSyncError,
        IntegrityError,
    ) as error:
        return _translate_error(error, "brand")


@router.put("/categories/{source_category_id}")
def put_category(
    source_category_id: SourceId,
    payload: CategorySyncPayload,
    database: DatabaseDep,
    credential: CredentialDep,
    idempotency_key: IdempotencyHeader = None,
):
    key = _require_idempotency_key(idempotency_key)
    if isinstance(key, JSONResponse):
        return key

    try:
        response_status, body = sync_category(
            database,
            credential.integration_client,
            source_category_id,
            payload,
            key,
        )
        return JSONResponse(status_code=response_status, content=body)
    except (
        InvalidIdempotencyKey,
        IdempotencyKeyReused,
        IdempotencyRequestInProgress,
        SequenceConflict,
        CatalogSyncError,
        IntegrityError,
    ) as error:
        return _translate_error(error, "category")


@router.put("/products/{source_product_id}")
def put_product(
    source_product_id: SourceId,
    payload: ProductSyncPayload,
    database: DatabaseDep,
    credential: CredentialDep,
    idempotency_key: IdempotencyHeader = None,
):
    key = _require_idempotency_key(idempotency_key)
    if isinstance(key, JSONResponse):
        return key

    try:
        response_status, body = sync_product(
            database,
            credential.integration_client,
            source_product_id,
            payload,
            key,
        )
        return JSONResponse(status_code=response_status, content=body)
    except ObjectStorageUnavailable:
        return error_response(
            503,
            "object_storage_unavailable",
            "O armazenamento de imagens está temporariamente indisponível.",
            retryable=True,
        )
    except (
        InvalidIdempotencyKey,
        IdempotencyKeyReused,
        IdempotencyRequestInProgress,
        SequenceConflict,
        CatalogSyncError,
        IntegrityError,
    ) as error:
        return _translate_error(error, "product")
