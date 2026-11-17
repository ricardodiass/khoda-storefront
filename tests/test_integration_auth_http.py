import asyncio
from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import uuid4

import httpx
import pytest
from fastapi import Depends, FastAPI
from fastapi import routing as fastapi_routing
from fastapi.dependencies import utils as fastapi_dependency_utils
from pydantic import SecretStr
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.config import Settings
from app.core.database import get_db
from app.modules.integration_auth import dependencies as integration_auth_dependencies
from app.modules.integration_auth.models import (
    IntegrationClient,
    IntegrationCredential,
    IntegrationCredentialScope,
)
from app.modules.integration_auth.services import (
    issue_credential,
    revoke_credential,
)

PEPPER = "0123456789abcdef" * 4


class LocalASGIClient:
    """Synchronous test helper that sends requests through in-process ASGI."""

    def __init__(self, app):
        self.app = app

    def request(self, method, path, **kwargs):
        async def run_sync_inline(callable_, *args, **function_kwargs):
            return callable_(*args, **function_kwargs)

        async def send_request():
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=self.app),
                base_url="http://testserver",
            ) as client:
                return await client.request(method, path, **kwargs)

        with pytest.MonkeyPatch.context() as monkeypatch:
            monkeypatch.setattr(
                fastapi_dependency_utils, "run_in_threadpool", run_sync_inline
            )
            monkeypatch.setattr(fastapi_routing, "run_in_threadpool", run_sync_inline)
            return asyncio.run(send_request())

    def get(self, path, **kwargs):
        return self.request("GET", path, **kwargs)

    def post(self, path, **kwargs):
        return self.request("POST", path, **kwargs)


def make_settings(*, with_pepper=True):
    pepper_settings = (
        {
            "m2m_pepper_keys": {"v1": SecretStr(PEPPER)},
            "m2m_current_pepper_version": "v1",
        }
        if with_pepper
        else {}
    )
    return Settings(
        _env_file=None,
        csrf_secret_key=SecretStr("test-csrf-secret-key-with-more-than-32-characters"),
        postgres_password=SecretStr("local-test-password"),
        **pepper_settings,
    )


@pytest.fixture
def http_auth():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    event.listen(
        engine,
        "connect",
        lambda connection, _: connection.execute("PRAGMA foreign_keys=ON"),
    )
    IntegrationClient.__table__.create(engine)
    IntegrationCredential.__table__.create(engine)
    IntegrationCredentialScope.__table__.create(engine)

    app = FastAPI()

    @app.get("/protected")
    def protected(
        credential: Annotated[
            IntegrationCredential,
            Depends(integration_auth_dependencies.get_integration_credential),
        ],
    ):
        return {
            "credential_id": str(credential.id),
            "client_code": credential.integration_client.code,
        }

    @app.get("/scoped")
    def scoped(
        credential: Annotated[
            IntegrationCredential,
            Depends(
                integration_auth_dependencies.require_integration_scopes(
                    "catalog:sync", "availability:sync"
                )
            ),
        ],
    ):
        return {"credential_id": str(credential.id)}

    @app.post("/protected-body")
    def protected_body(
        credential: Annotated[
            IntegrationCredential,
            Depends(integration_auth_dependencies.get_integration_credential),
        ],
    ):
        return {"credential_id": str(credential.id)}

    async def override_get_db():
        with Session(engine) as database:
            yield database

    app.dependency_overrides[get_db] = override_get_db
    try:
        with pytest.MonkeyPatch.context() as monkeypatch:
            monkeypatch.setattr(
                integration_auth_dependencies, "settings", make_settings()
            )
            yield LocalASGIClient(app), engine
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def issue_token(
    engine,
    scopes=("catalog:sync",),
    *,
    is_active=True,
    expires_at=None,
    now=None,
):
    with Session(engine) as database:
        client = IntegrationClient(
            code=f"test-client-{uuid4().hex}",
            name="Test Client",
            is_active=is_active,
        )
        database.add(client)
        database.flush()
        issued = issue_credential(
            database,
            client,
            scopes,
            settings=make_settings(),
            expires_at=expires_at,
            now=now,
        )
        database.commit()
        return issued.token, issued.credential.id, client.id


def test_missing_authorization_header_returns_generic_401(http_auth):
    client, _ = http_auth

    response = client.get("/protected")

    assert response.status_code == 401
    assert response.json() == {"detail": "Credenciais de integração inválidas."}
    assert response.headers["www-authenticate"] == "Bearer"


@pytest.mark.parametrize(
    "authorization",
    ["Basic sometoken", "Bearer", "Bearer  token", "Bearer token extra"],
)
def test_non_bearer_or_malformed_authorization_returns_401(http_auth, authorization):
    client, _ = http_auth

    response = client.get("/protected", headers={"Authorization": authorization})

    assert response.status_code == 401
    assert response.json() == {"detail": "Credenciais de integração inválidas."}


def test_invalid_and_unknown_tokens_return_401(http_auth):
    client, _ = http_auth
    for token in ("malformed", f"{'x' * 22}.{'A' * 43}"):
        response = client.get(
            "/protected", headers={"Authorization": f"Bearer {token}"}
        )
        assert response.status_code == 401
        assert response.json() == {"detail": "Credenciais de integração inválidas."}


def test_expired_revoked_and_inactive_credentials_return_401(http_auth):
    client, engine = http_auth

    created_at = datetime.now(UTC) - timedelta(days=2)
    expired_token, _, _ = issue_token(
        engine,
        expires_at=created_at + timedelta(days=1),
        now=created_at,
    )
    expired_response = client.get(
        "/protected", headers={"Authorization": f"Bearer {expired_token}"}
    )
    assert expired_response.status_code == 401

    revoked_token, revoked_id, _ = issue_token(engine)
    with Session(engine) as database:
        credential = database.get(IntegrationCredential, revoked_id)
        revoke_credential(database, credential, reason="test")
        database.commit()
    revoked_response = client.get(
        "/protected", headers={"Authorization": f"Bearer {revoked_token}"}
    )
    assert revoked_response.status_code == 401

    inactive_token, _, _ = issue_token(engine, is_active=False)
    inactive_response = client.get(
        "/protected", headers={"Authorization": f"Bearer {inactive_token}"}
    )
    assert inactive_response.status_code == 401


def test_valid_credential_is_available_to_route(http_auth):
    client, engine = http_auth
    token, credential_id, _ = issue_token(engine)

    response = client.get("/protected", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 200
    assert response.json()["credential_id"] == str(credential_id)
    assert response.json()["client_code"].startswith("test-client-")


def test_valid_credential_with_all_required_scopes_is_accepted(http_auth):
    client, engine = http_auth
    token, credential_id, _ = issue_token(
        engine, scopes=("catalog:sync", "availability:sync")
    )

    response = client.get("/scoped", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 200
    assert response.json() == {"credential_id": str(credential_id)}


def test_valid_credential_missing_one_required_scope_returns_403(http_auth):
    client, engine = http_auth
    token, _credential_id, _client_id = issue_token(engine, scopes=("catalog:sync",))

    response = client.get("/scoped", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 403
    assert response.json() == {"detail": "Escopos insuficientes."}


def test_dependency_rejects_unallowed_configured_scope():
    with pytest.raises(ValueError, match="não permitidos|not allowed"):
        integration_auth_dependencies.require_integration_scopes("catalog:delete")


def test_dependency_rejects_duplicate_configured_scopes():
    with pytest.raises(ValueError, match="Duplicate required integration scopes"):
        integration_auth_dependencies.require_integration_scopes(
            "catalog:sync", "catalog:sync"
        )


def test_token_is_not_accepted_from_query_cookie_or_request_body(http_auth):
    client, engine = http_auth
    token, _, _ = issue_token(engine)

    query_response = client.get("/protected", params={"token": token})
    cookie_response = client.get("/protected", headers={"Cookie": f"token={token}"})
    body_response = client.post("/protected-body", json={"token": token})

    assert query_response.status_code == 401
    assert cookie_response.status_code == 401
    assert body_response.status_code == 401


def test_authentication_response_does_not_leak_token_or_secret(http_auth):
    client, engine = http_auth
    token, _, _ = issue_token(engine)
    key_id, secret = token.split(".")
    altered_secret = ("A" if secret[0] != "A" else "B") + secret[1:]
    invalid_token = f"{key_id}.{altered_secret}"

    response = client.get(
        "/protected", headers={"Authorization": f"Bearer {invalid_token}"}
    )

    assert response.status_code == 401
    assert invalid_token not in response.text
    assert altered_secret not in response.text


def test_missing_pepper_configuration_returns_generic_503_without_secrets(
    http_auth, monkeypatch
):
    client, engine = http_auth
    token, _, _ = issue_token(engine)
    monkeypatch.setattr(
        integration_auth_dependencies, "settings", make_settings(with_pepper=False)
    )

    response = client.get("/protected", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 503
    assert response.json() == {"detail": "Autenticação de integração indisponível."}
    assert token not in response.text
    assert PEPPER not in response.text


def test_operations_read_is_an_allowed_required_scope():
    dependency = integration_auth_dependencies.require_integration_scopes(
        "operations:read"
    )

    assert callable(dependency)
