import base64
import hashlib
import hmac
import re
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import SecretStr
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.modules.integration_auth.models import (
    IntegrationClient,
    IntegrationCredential,
    IntegrationCredentialScope,
)
from app.modules.integration_auth.services import (
    M2MConfigurationError,
    issue_credential,
    revoke_credential,
    rotate_credential,
    set_client_active,
    verify_credential,
)

PEPPER = "0123456789abcdef" * 4
NOW = datetime(2026, 5, 1, 12, tzinfo=UTC)
HMAC_CONTEXT = b"khoda-integration-credential-v1\x00"


def make_settings(*, keyring=None, current="v1"):
    return Settings(
        _env_file=None,
        csrf_secret_key=SecretStr("test-csrf-secret-key-with-more-than-32-characters"),
        postgres_password=SecretStr("local-test-password"),
        m2m_pepper_keys=keyring if keyring is not None else {"v1": SecretStr(PEPPER)},
        m2m_current_pepper_version=current,
    )


@pytest.fixture
def session():
    engine = create_engine("sqlite:///:memory:")
    event.listen(
        engine,
        "connect",
        lambda connection, _: connection.execute("PRAGMA foreign_keys=ON"),
    )
    IntegrationClient.__table__.create(engine)
    IntegrationCredential.__table__.create(engine)
    IntegrationCredentialScope.__table__.create(engine)
    with Session(engine) as database:
        yield database
    engine.dispose()


@pytest.fixture
def client(session):
    value = IntegrationClient(code="warehouse", name="Warehouse")
    session.add(value)
    session.flush()
    return value


def issue(session, client, *, scopes=("catalog:sync",), **kwargs):
    return issue_credential(
        session, client, scopes, settings=make_settings(), now=NOW, **kwargs
    )


def test_issued_token_has_required_format_entropy_and_unique_values(session, client):
    one = issue(session, client)
    two = issue(session, client)

    assert re.fullmatch(r"[A-Za-z0-9_-]{22}\.[A-Za-z0-9_-]{43}", one.token)
    key_id, secret = one.token.split(".")
    assert len(base64.urlsafe_b64decode(secret + "=")) == 32
    assert key_id == one.credential.key_id
    assert two.token != one.token


def test_only_peppered_hash_is_persisted_and_key_id_is_bound(session, client):
    issued = issue(session, client)
    key_id, secret_text = issued.token.split(".")
    secret = base64.urlsafe_b64decode(secret_text + "=")
    pepper = bytes.fromhex(PEPPER)
    expected = hmac.new(
        pepper, HMAC_CONTEXT + key_id.encode() + b"\x00" + secret, hashlib.sha256
    ).digest()

    assert issued.credential.secret_hash == expected
    assert len(issued.credential.secret_hash) == 32
    assert issued.credential.pepper_version == "v1"
    assert issued.token.encode() not in repr(issued.credential).encode()
    assert secret_text.encode() not in issued.credential.secret_hash
    other_key_id_hash = hmac.new(
        pepper, HMAC_CONTEXT + b"different-key-id\x00" + secret, hashlib.sha256
    ).digest()
    assert not hmac.compare_digest(expected, other_key_id_hash)


def test_valid_token_verifies_and_altered_or_malformed_tokens_fail(session, client):
    issued = issue(session, client)

    session.expire(issued.credential)
    assert verify_credential(session, issued.token, settings=make_settings(), now=NOW)
    assert (
        verify_credential(
            session,
            issued.token[:-1] + ("A" if issued.token[-1] != "A" else "B"),
            settings=make_settings(),
            now=NOW,
        )
        is None
    )
    assert (
        verify_credential(session, "not-a-token", settings=make_settings(), now=NOW)
        is None
    )
    assert (
        verify_credential(
            session, f"{'x' * 22}.{'A' * 43}", settings=make_settings(), now=NOW
        )
        is None
    )


def test_unknown_expired_and_revoked_credentials_are_uniformly_invalid(session, client):
    issued = issue(session, client)
    assert (
        verify_credential(
            session, f"{'x' * 22}.{'A' * 43}", settings=make_settings(), now=NOW
        )
        is None
    )

    expired = issue(
        session,
        client,
        expires_at=NOW + timedelta(seconds=1),
        scopes=("catalog:publish",),
    )
    assert (
        verify_credential(
            session,
            expired.token,
            settings=make_settings(),
            now=NOW + timedelta(seconds=1),
        )
        is None
    )

    revoke_credential(session, issued.credential, reason="test", now=NOW)
    assert (
        verify_credential(session, issued.token, settings=make_settings(), now=NOW)
        is None
    )


def test_blocked_client_invalidates_credentials_and_reactivation_restores_them(
    session, client
):
    issued = issue(session, client)
    set_client_active(session, client, is_active=False)
    assert (
        verify_credential(session, issued.token, settings=make_settings(), now=NOW)
        is None
    )

    set_client_active(session, client, is_active=True)
    assert verify_credential(session, issued.token, settings=make_settings(), now=NOW)


def test_missing_current_or_historical_pepper_fails_closed(session, client):
    issued = issue(session, client)
    missing = make_settings(keyring={}, current=None)
    with pytest.raises(M2MConfigurationError):
        issue_credential(session, client, ["catalog:sync"], settings=missing)
    with pytest.raises(M2MConfigurationError):
        verify_credential(session, issued.token, settings=missing)

    issued.credential.pepper_version = "v0"
    with pytest.raises(M2MConfigurationError):
        verify_credential(session, issued.token, settings=make_settings(), now=NOW)


def test_invalid_pepper_configuration_fails_closed(session, client):
    invalid = Settings.model_construct(
        m2m_pepper_keys={"v1": SecretStr("not-a-hex-key")},
        m2m_current_pepper_version="v1",
    )

    with pytest.raises(M2MConfigurationError):
        issue_credential(session, client, ["catalog:sync"], settings=invalid)
    with pytest.raises(M2MConfigurationError):
        verify_credential(session, "malformed", settings=invalid)


def test_rotation_copies_scopes_keeps_both_valid_and_allows_independent_revocation(
    session, client
):
    old = issue(session, client, scopes=("catalog:sync", "availability:sync"))
    new = rotate_credential(session, old.credential, settings=make_settings(), now=NOW)

    assert new.credential.key_id != old.credential.key_id
    assert {item.scope for item in new.credential.scopes} == {
        "catalog:sync",
        "availability:sync",
    }
    assert verify_credential(session, old.token, settings=make_settings(), now=NOW)
    assert verify_credential(session, new.token, settings=make_settings(), now=NOW)

    revoke_credential(session, old.credential, reason="rotated", now=NOW)
    assert (
        verify_credential(session, old.token, settings=make_settings(), now=NOW) is None
    )
    assert verify_credential(session, new.token, settings=make_settings(), now=NOW)


def test_rotation_supports_pepper_version_transition(session, client):
    pepper_v1 = "0123456789abcdef" * 4
    pepper_v2 = "fedcba9876543210" * 4
    settings_v1 = make_settings(keyring={"v1": SecretStr(pepper_v1)}, current="v1")
    original = issue_credential(
        session,
        client,
        ["catalog:sync"],
        settings=settings_v1,
        now=NOW,
    )

    settings_v2 = make_settings(
        keyring={"v1": SecretStr(pepper_v1), "v2": SecretStr(pepper_v2)},
        current="v2",
    )
    rotated = rotate_credential(
        session, original.credential, settings=settings_v2, now=NOW
    )

    assert original.credential.pepper_version == "v1"
    assert rotated.credential.pepper_version == "v2"
    assert verify_credential(session, original.token, settings=settings_v2, now=NOW)
    assert verify_credential(session, rotated.token, settings=settings_v2, now=NOW)

    settings_without_v1 = make_settings(
        keyring={"v2": SecretStr(pepper_v2)}, current="v2"
    )
    with pytest.raises(M2MConfigurationError):
        verify_credential(
            session, original.token, settings=settings_without_v1, now=NOW
        )
    assert verify_credential(
        session, rotated.token, settings=settings_without_v1, now=NOW
    )


def test_revocation_is_idempotent(session, client):
    issued = issue(session, client)
    first = revoke_credential(session, issued.credential, reason="first", now=NOW)
    original_time = first.revoked_at
    later = revoke_credential(
        session,
        issued.credential,
        reason="second",
        now=NOW + timedelta(days=1),
    )

    assert later.revoked_at == original_time
    assert later.revocation_reason == "first"


def test_rotation_rejects_missing_or_revoked_credentials(session, client):
    issued = issue(session, client)
    missing = IntegrationCredential(
        id=uuid.uuid4(),
        integration_client_id=client.id,
        key_id="x" * 22,
        secret_hash=b"x" * 32,
        pepper_version="v1",
        label="missing",
        created_at=NOW,
        expires_at=NOW + timedelta(days=1),
    )
    with pytest.raises(ValueError):
        rotate_credential(session, missing, settings=make_settings(), now=NOW)

    revoke_credential(session, issued.credential, reason="revoked", now=NOW)
    with pytest.raises(ValueError):
        rotate_credential(session, issued.credential, settings=make_settings(), now=NOW)


@pytest.mark.parametrize(
    "scopes",
    [(), ("unknown:scope",), ("catalog:sync", "catalog:sync")],
)
def test_invalid_scope_inputs_are_rejected(session, client, scopes):
    with pytest.raises(ValueError):
        issue(session, client, scopes=scopes)


@pytest.mark.parametrize(
    "expires_at",
    [NOW, NOW - timedelta(seconds=1), datetime(2027, 1, 1)],
)
def test_invalid_expiration_dates_are_rejected(session, client, expires_at):
    with pytest.raises(ValueError):
        issue(session, client, expires_at=expires_at)


def test_default_expiration_and_explicit_expiration_are_accepted(session, client):
    default = issue(session, client)
    assert default.credential.expires_at == NOW + timedelta(days=180)

    explicit_date = NOW + timedelta(days=10)
    explicit = issue(session, client, expires_at=explicit_date)
    assert explicit.credential.expires_at == explicit_date


def test_service_operations_flush_without_committing(session, client, monkeypatch):
    calls = []

    def unexpected_commit():
        calls.append("commit")
        raise AssertionError("service must not commit")

    monkeypatch.setattr(session, "commit", unexpected_commit)
    issued = issue(session, client)
    rotated = rotate_credential(
        session, issued.credential, settings=make_settings(), now=NOW
    )
    revoke_credential(session, issued.credential, reason="test", now=NOW)
    set_client_active(session, client, is_active=False)

    assert calls == []
    assert (
        session.scalar(
            select(IntegrationCredential).where(
                IntegrationCredential.id == rotated.credential.id
            )
        )
        is not None
    )
    session.rollback()
    assert session.scalar(select(IntegrationCredential)) is None


def test_generated_key_id_has_at_least_128_bits_and_client_uses_uuid(session, client):
    issued = issue(session, client)
    assert isinstance(client.id, uuid.UUID)
    assert len(issued.credential.key_id) == 22


def test_operations_read_scope_can_be_issued_and_rotated(session, client):
    issued = issue(session, client, scopes=("operations:read",))

    assert {item.scope for item in issued.credential.scopes} == {"operations:read"}

    rotated = rotate_credential(
        session, issued.credential, settings=make_settings(), now=NOW
    )

    assert {item.scope for item in rotated.credential.scopes} == {"operations:read"}
