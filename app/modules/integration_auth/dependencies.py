"""FastAPI dependencies for HTTP M2M credential authentication."""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.modules.integration_auth.models import IntegrationCredential
from app.modules.integration_auth.services import (
    ALLOWED_SCOPES,
    M2MConfigurationError,
    verify_credential,
)

_bearer_scheme = HTTPBearer(auto_error=False)
_INVALID_CREDENTIAL = "Credenciais de integração inválidas."
DatabaseDep = Annotated[Session, Depends(get_db)]
BearerCredentials = Annotated[
    HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)
]


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=_INVALID_CREDENTIAL,
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_integration_credential(
    database: DatabaseDep,
    credentials: BearerCredentials,
) -> IntegrationCredential:
    """Authenticate a Bearer token supplied in the Authorization header only."""
    if credentials is None:
        raise _unauthorized()

    try:
        credential = verify_credential(
            database,
            credentials.credentials,
            settings=settings,
        )
    except M2MConfigurationError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Autenticação de integração indisponível.",
        ) from error

    if credential is None:
        raise _unauthorized()
    return credential


def require_integration_scopes(
    *required_scopes: str,
) -> Callable[..., IntegrationCredential]:
    """Create a dependency requiring every listed, allowed scope."""
    if len(set(required_scopes)) != len(required_scopes):
        raise ValueError("Duplicate required integration scopes are not allowed.")
    if set(required_scopes) - ALLOWED_SCOPES:
        raise ValueError("One or more required integration scopes are not allowed.")

    def dependency(
        credential: Annotated[
            IntegrationCredential, Depends(get_integration_credential)
        ],
    ) -> IntegrationCredential:
        granted_scopes = {scope.scope for scope in credential.scopes}
        if not set(required_scopes).issubset(granted_scopes):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Escopos insuficientes.",
            )
        return credential

    dependency.__name__ = (
        "require_integration_scopes_" + "_".join(required_scopes)
        if required_scopes
        else "require_integration_credential"
    )
    return dependency
