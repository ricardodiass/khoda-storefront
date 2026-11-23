from __future__ import annotations

from collections.abc import Iterator
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.object_storage import (
    ObjectStorageObjectNotFound,
    ObjectStorageUnavailable,
    get_product_image,
)
from app.modules.catalog.models import Product, ProductImage

router = APIRouter()


@router.get(
    "/media/products/{image_id}",
    name="product_image",
    include_in_schema=False,
)
def product_image(
    image_id: UUID,
    database: Annotated[Session, Depends(get_db)],
) -> StreamingResponse:
    image = database.scalar(
        select(ProductImage)
        .join(Product, Product.id == ProductImage.product_id)
        .where(
            ProductImage.id == image_id,
            Product.status == "published",
        )
    )

    if image is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Imagem não encontrada.",
        )

    media_type = image.media_type or "image/webp"

    # O catálogo sincronizado aceita somente imagens WebP.
    if media_type != "image/webp":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Imagem não encontrada.",
        )

    try:
        stored_object = get_product_image(image.storage_key)
    except ObjectStorageObjectNotFound as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Imagem não encontrada.",
        ) from error
    except ObjectStorageUnavailable as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Armazenamento de imagens indisponível.",
            headers={"Retry-After": "60"},
        ) from error

    body = stored_object.get("Body")
    metadata = stored_object.get("Metadata") or {}

    content_length = stored_object.get("ContentLength")
    content_type = stored_object.get("ContentType")
    stored_sha256 = metadata.get("sha256")

    metadata_mismatch = (
        body is None
        or not hasattr(body, "iter_chunks")
        or content_type != media_type
        or (
            image.size_bytes is not None
            and content_length != image.size_bytes
        )
        or (
            image.sha256 is not None
            and stored_sha256 != image.sha256
        )
    )

    if metadata_mismatch:
        if body is not None and hasattr(body, "close"):
            body.close()

        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Não foi possível validar a imagem armazenada.",
            headers={"Retry-After": "60"},
        )

    def stream_body() -> Iterator[bytes]:
        try:
            yield from body.iter_chunks(chunk_size=64 * 1024)
        finally:
            body.close()

    headers = {
        "Cache-Control": "public, max-age=3600, must-revalidate",
        "X-Content-Type-Options": "nosniff",
    }

    if content_length is not None:
        headers["Content-Length"] = str(content_length)

    if image.sha256:
        headers["ETag"] = f'"{image.sha256}"'

    return StreamingResponse(
        stream_body(),
        media_type=media_type,
        headers=headers,
    )
