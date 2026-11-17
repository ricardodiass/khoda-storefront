"""Canonical product snapshot serialization and SHA-256 hashing."""

import hashlib
import json
from typing import Any

CANONICALIZATION_VERSION = "khoda-product-snapshot-v1"


def _validate_json_value(value: object, path: str = "$") -> None:
    if value is None or isinstance(value, (str, bool)):
        return

    if isinstance(value, int):
        return

    if isinstance(value, float):
        raise ValueError(f"{path}: float não é permitido no snapshot.")

    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise ValueError(f"{path}: chaves JSON devem ser strings.")
            _validate_json_value(item, f"{path}.{key}")
        return

    if isinstance(value, list):
        for index, item in enumerate(value):
            _validate_json_value(item, f"{path}[{index}]")
        return

    raise ValueError(f"{path}: tipo não permitido no snapshot: {type(value).__name__}")


def canonical_product_snapshot_bytes(product: dict[str, Any]) -> bytes:
    """Serialize the product object using the shared canonicalization rules."""
    if not isinstance(product, dict):
        raise ValueError("O snapshot do produto deve ser um objeto JSON.")

    _validate_json_value(product)

    try:
        serialized = json.dumps(
            product,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
        return serialized.encode()
    except (UnicodeEncodeError, TypeError, ValueError) as error:
        raise ValueError("Não foi possível canonicalizar o snapshot.") from error


def hash_product_snapshot(product: dict[str, Any]) -> str:
    """Return the lowercase SHA-256 digest of the canonical product object."""
    content = canonical_product_snapshot_bytes(product)
    return hashlib.sha256(content).hexdigest()
