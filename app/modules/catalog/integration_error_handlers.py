from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exception_handlers import (
    http_exception_handler,
    request_validation_exception_handler,
)
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

_PREFIX = "/api/integrations/v1"


def _is_integration_request(request: Request) -> bool:
    path = request.url.path
    return path == _PREFIX or path.startswith(f"{_PREFIX}/")


def _envelope(
    *,
    status_code: int,
    code: str,
    message: str,
    details: list[dict] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={
            "error": {
                "code": code,
                "message": message,
                "retryable": status_code == 503,
                "details": details or [],
            },
            "request_id": str(uuid4()),
        },
        headers=headers,
    )


async def integration_http_exception_handler(
    request: Request,
    exc: StarletteHTTPException,
):
    if not _is_integration_request(request):
        return await http_exception_handler(request, exc)

    messages = {
        401: (
            "integration_unauthorized",
            "Credenciais de integração inválidas.",
        ),
        403: (
            "insufficient_scope",
            "A credencial não possui os escopos necessários.",
        ),
        503: (
            "integration_auth_unavailable",
            "Autenticação de integração indisponível.",
        ),
    }
    code, message = messages.get(
        exc.status_code,
        ("http_error", "A requisição não pode ser processada."),
    )

    headers = {}
    if exc.headers and "WWW-Authenticate" in exc.headers:
        headers["WWW-Authenticate"] = exc.headers["WWW-Authenticate"]

    return _envelope(
        status_code=exc.status_code,
        code=code,
        message=message,
        headers=headers or None,
    )


async def integration_validation_exception_handler(
    request: Request,
    exc: RequestValidationError,
):
    if not _is_integration_request(request):
        return await request_validation_exception_handler(request, exc)

    details = []
    for error in exc.errors():
        location = list(error.get("loc", ()))
        if location and location[0] == "body":
            location.pop(0)

        details.append(
            {
                "field": ".".join(str(part) for part in location),
                "reason": error.get("type", "invalid"),
            }
        )

    return _envelope(
        status_code=422,
        code="validation_error",
        message="A requisição contém campos inválidos.",
        details=details,
    )


def register_integration_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(
        StarletteHTTPException,
        integration_http_exception_handler,
    )
    app.add_exception_handler(
        RequestValidationError,
        integration_validation_exception_handler,
    )
