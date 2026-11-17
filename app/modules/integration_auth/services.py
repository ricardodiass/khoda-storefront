"""Service operations for issuing and managing M2M credentials.

These operations flush but never commit their Session. Callers should reveal an
issued token to an operator only after the surrounding transaction commits.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.modules.integration_auth.models import (
    IntegrationClient,
    IntegrationCredential,
    IntegrationCredentialScope,
)

ALLOWED_SCOPES = frozenset(
    {"catalog:sync", "catalog:publish", "availability:sync", "operations:read"}
)
DEFAULT_CREDENTIAL_LIFETIME = timedelta(days=180)
_TOKEN_PATTERN = re.compile(r"([A-Za-z0-9_-]{22})\.([A-Za-z0-9_-]{43})\Z")
_HMAC_CONTEXT = b"khoda-integration-credential-v1\x00"


class M2MConfigurationError(RuntimeError):
    """Raised when the pepper configuration is missing or unusable."""


class InvalidIntegrationCredential(ValueError):
    """Raised when an operator attempts to manage an unknown credential."""


@dataclass(frozen=True)
class IssuedCredential:
    """Credential record and one-time token returned by issuance or rotation."""

    credential: IntegrationCredential
    token: str


def _pepper(settings: Settings, version: str | None = None) -> tuple[str, bytes]:
    keyring = settings.m2m_pepper_keys
    if not keyring:
        raise M2MConfigurationError("M2M pepper keyring is not configured.")

    selected_version = version or settings.m2m_current_pepper_version
    if not selected_version:
        raise M2MConfigurationError("Current M2M pepper version is not configured.")

    secret = keyring.get(selected_version)
    if secret is None:
        raise M2MConfigurationError(
            f"M2M pepper version {selected_version!r} is not configured."
        )

    try:
        value = secret.get_secret_value()
        pepper_bytes = bytes.fromhex(value)
    except (AttributeError, TypeError, ValueError) as error:
        raise M2MConfigurationError("M2M pepper configuration is invalid.") from error

    if len(pepper_bytes) != 32:
        raise M2MConfigurationError("M2M peppers must contain exactly 32 bytes.")

    return selected_version, pepper_bytes


def _credential_digest(key_id: str, secret: bytes, pepper: bytes) -> bytes:
    message = _HMAC_CONTEXT + key_id.encode("ascii") + b"\x00" + secret
    return hmac.new(pepper, message, hashlib.sha256).digest()


def _new_key_material(pepper: bytes) -> tuple[str, str, bytes]:
    key_id = secrets.token_urlsafe(16)
    secret_bytes = secrets.token_bytes(32)
    secret_text = base64.urlsafe_b64encode(secret_bytes).rstrip(b"=").decode("ascii")
    return key_id, secret_text, _credential_digest(key_id, secret_bytes, pepper)


def _validate_scopes(scopes: list[str] | tuple[str, ...]) -> tuple[str, ...]:
    if not scopes:
        raise ValueError("At least one credential scope is required.")
    if len(set(scopes)) != len(scopes):
        raise ValueError("Duplicate credential scopes are not allowed.")
    invalid = set(scopes) - ALLOWED_SCOPES
    if invalid:
        raise ValueError("One or more credential scopes are not allowed.")
    return tuple(scopes)


def _expiry(expires_at: datetime | None, now: datetime) -> datetime:
    if expires_at is None:
        return now + DEFAULT_CREDENTIAL_LIFETIME
    if expires_at.tzinfo is None or expires_at.utcoffset() is None:
        raise ValueError("Credential expiration must be timezone-aware.")
    normalized = expires_at.astimezone(UTC)
    if normalized <= now:
        raise ValueError("Credential expiration must be in the future.")
    return normalized


def _utc(value: datetime) -> datetime:
    """Treat SQLite's naive datetime values as UTC."""
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def issue_credential(
    session: Session,
    integration_client: IntegrationClient,
    scopes: list[str] | tuple[str, ...],
    *,
    settings: Settings,
    expires_at: datetime | None = None,
    label: str = "Integration credential",
    now: datetime | None = None,
) -> IssuedCredential:
    """Issue a credential. The token must be disclosed only after commit."""
    if (
        not isinstance(integration_client, IntegrationClient)
        or not integration_client.id
    ):
        raise ValueError("An existing integration client is required.")
    selected_scopes = _validate_scopes(scopes)
    current_time = _utc(now or datetime.now(UTC))
    expiry = _expiry(expires_at, current_time)
    pepper_version, pepper = _pepper(settings)
    key_id, secret_text, digest = _new_key_material(pepper)

    credential = IntegrationCredential(
        integration_client=integration_client,
        key_id=key_id,
        secret_hash=digest,
        pepper_version=pepper_version,
        label=label,
        created_at=current_time,
        expires_at=expiry,
    )
    credential.scopes.extend(
        IntegrationCredentialScope(scope=scope) for scope in selected_scopes
    )
    session.add(credential)
    session.flush()
    return IssuedCredential(credential=credential, token=f"{key_id}.{secret_text}")


def verify_credential(
    session: Session,
    token: str,
    *,
    settings: Settings,
    now: datetime | None = None,
) -> IntegrationCredential | None:
    """Return the credential if valid, otherwise uniformly return ``None``."""
    # Check configuration even for malformed/unknown tokens so missing keyring
    # state cannot be confused with an ordinary invalid credential.
    _pepper(settings)
    if not isinstance(token, str):
        return None
    matched = _TOKEN_PATTERN.fullmatch(token)
    if matched is None:
        return None

    key_id, secret_text = matched.groups()
    try:
        secret_bytes = base64.b64decode(
            secret_text + "=", altchars=b"-_", validate=True
        )
    except (binascii.Error, ValueError):
        return None
    if len(secret_bytes) != 32:
        return None
    if (
        base64.urlsafe_b64encode(secret_bytes).rstrip(b"=").decode("ascii")
        != secret_text
    ):
        return None

    credential = session.scalar(
        select(IntegrationCredential)
        .where(IntegrationCredential.key_id == key_id)
        .join(IntegrationCredential.integration_client)
    )
    if credential is None:
        return None

    current_time = _utc(now or datetime.now(UTC))
    if (
        not credential.integration_client.is_active
        or credential.revoked_at is not None
        or _utc(credential.expires_at) <= current_time
    ):
        return None

    _, pepper = _pepper(settings, credential.pepper_version)
    candidate = _credential_digest(key_id, secret_bytes, pepper)
    if not hmac.compare_digest(candidate, credential.secret_hash):
        return None
    return credential


def rotate_credential(
    session: Session,
    credential: IntegrationCredential,
    *,
    settings: Settings,
    expires_at: datetime | None = None,
    label: str | None = None,
    now: datetime | None = None,
) -> IssuedCredential:
    """Issue a replacement with copied scopes; the old credential stays valid."""
    existing = session.get(IntegrationCredential, credential.id)
    if existing is None or existing.revoked_at is not None:
        raise InvalidIntegrationCredential("Credential cannot be rotated.")
    scopes = tuple(scope.scope for scope in existing.scopes)
    return issue_credential(
        session,
        existing.integration_client,
        scopes,
        settings=settings,
        expires_at=expires_at,
        label=label or existing.label,
        now=now,
    )


def revoke_credential(
    session: Session,
    credential: IntegrationCredential,
    *,
    reason: str,
    now: datetime | None = None,
) -> IntegrationCredential:
    """Revoke a credential once, preserving the original revocation timestamp."""
    existing = session.get(IntegrationCredential, credential.id)
    if existing is None:
        raise InvalidIntegrationCredential("Credential does not exist.")
    if existing.revoked_at is None:
        timestamp = _utc(now or datetime.now(UTC))
        if timestamp < _utc(existing.created_at):
            raise ValueError("Revocation time cannot precede credential creation.")
        existing.revoked_at = timestamp
        existing.revocation_reason = reason
        session.flush()
    return existing


def set_client_active(
    session: Session, integration_client: IntegrationClient, *, is_active: bool
) -> IntegrationClient:
    """Block or reactivate a client without changing its credentials."""
    existing = session.get(IntegrationClient, integration_client.id)
    if existing is None:
        raise ValueError("Integration client does not exist.")
    existing.is_active = is_active
    session.flush()
    return existing
