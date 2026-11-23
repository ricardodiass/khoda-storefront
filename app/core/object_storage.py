from __future__ import annotations

from typing import Any

import boto3
from botocore.exceptions import BotoCoreError, ClientError

from app.core.config import settings


class ObjectStorageUnavailable(RuntimeError):
    """Storage configuration, credentials or service are unavailable."""


class ObjectStorageObjectNotFound(RuntimeError):
    """The requested object does not exist."""


class ObjectStorageObjectMismatch(RuntimeError):
    """Stored object metadata does not match the catalog snapshot."""


def _client():
    if not all(
        (
            settings.object_storage_bucket,
            settings.object_storage_access_key_id,
            settings.object_storage_secret_access_key,
        )
    ):
        raise ObjectStorageUnavailable(
            "O armazenamento de imagens não está configurado."
        )

    try:
        return boto3.client(
            "s3",
            endpoint_url=settings.object_storage_endpoint_url,
            region_name=settings.object_storage_region,
            aws_access_key_id=(
                settings.object_storage_access_key_id.get_secret_value()
            ),
            aws_secret_access_key=(
                settings.object_storage_secret_access_key.get_secret_value()
            ),
        )
    except (BotoCoreError, ValueError) as error:
        raise ObjectStorageUnavailable(
            "Não foi possível inicializar o armazenamento."
        ) from error


def verify_product_image(
    *,
    storage_key: str,
    size_bytes: int,
    sha256: str,
) -> dict[str, Any]:
    client = _client()

    try:
        result = client.head_object(
            Bucket=settings.object_storage_bucket,
            Key=storage_key,
        )
    except ClientError as error:
        error_code = str(error.response.get("Error", {}).get("Code", ""))
        status_code = error.response.get("ResponseMetadata", {}).get(
            "HTTPStatusCode"
        )

        if error_code in {"404", "NoSuchKey", "NotFound"} or status_code == 404:
            raise ObjectStorageObjectNotFound(storage_key) from error

        raise ObjectStorageUnavailable(
            "Falha ao consultar o arquivo no armazenamento."
        ) from error
    except BotoCoreError as error:
        raise ObjectStorageUnavailable(
            "Falha de comunicação com o armazenamento."
        ) from error

    metadata = result.get("Metadata", {})

    if (
        result.get("ContentLength") != size_bytes
        or result.get("ContentType") != "image/webp"
        or metadata.get("sha256") != sha256
    ):
        raise ObjectStorageObjectMismatch(
            "O arquivo armazenado não corresponde aos metadados recebidos."
        )

    return result


def get_product_image(storage_key: str):
    client = _client()
    try:
        return client.get_object(
            Bucket=settings.object_storage_bucket,
            Key=storage_key,
        )
    except ClientError as error:
        error_code = str(error.response.get("Error", {}).get("Code", ""))
        if error_code in {"404", "NoSuchKey", "NotFound"}:
            raise ObjectStorageObjectNotFound(storage_key) from error
        raise ObjectStorageUnavailable(
            "Não foi possível recuperar a imagem."
        ) from error
    except BotoCoreError as error:
        raise ObjectStorageUnavailable(
            "Falha de comunicação com o armazenamento."
        ) from error
