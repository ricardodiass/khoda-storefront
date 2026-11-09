import base64
import hashlib
import hmac
import re
import secrets
from urllib.parse import urlsplit

from fastapi import HTTPException, Request, Response, status

CSRF_COOKIE_NAME = "khoda_csrf"
CSRF_COOKIE_MAX_AGE = 60 * 60 * 24 * 30

_TOKEN_PATTERN = re.compile(r"^[A-Za-z0-9_-]{43}\.[A-Za-z0-9_-]{43}$")


def _sign_nonce(nonce: str, secret: str) -> str:
    digest = hmac.new(
        secret.encode("utf-8"),
        nonce.encode("ascii"),
        hashlib.sha256,
    ).digest()

    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def generate_csrf_token(secret: str) -> str:
    nonce = secrets.token_urlsafe(32)
    signature = _sign_nonce(nonce, secret)

    return f"{nonce}.{signature}"


def verify_csrf_token(token: str, secret: str) -> bool:
    if not isinstance(token, str) or len(token) != 87:
        return False

    if not _TOKEN_PATTERN.fullmatch(token):
        return False

    nonce, signature = token.split(".", maxsplit=1)
    expected_signature = _sign_nonce(nonce, secret)

    return hmac.compare_digest(signature, expected_signature)


def validate_csrf_token(
    form_token: str | None,
    cookie_token: str | None,
    secret: str,
) -> bool:
    if not isinstance(form_token, str) or not isinstance(cookie_token, str):
        return False

    if len(form_token) != 87 or len(cookie_token) != 87:
        return False

    if not hmac.compare_digest(form_token, cookie_token):
        return False

    return verify_csrf_token(cookie_token, secret)


def get_or_create_csrf_token(
    request: Request,
    secret: str,
) -> tuple[str, bool]:
    token = request.cookies.get(CSRF_COOKIE_NAME)

    if token and verify_csrf_token(token, secret):
        return token, False

    return generate_csrf_token(secret), True


def set_csrf_cookie(
    response: Response,
    token: str,
    secure: bool,
) -> None:
    response.set_cookie(
        key=CSRF_COOKIE_NAME,
        value=token,
        max_age=CSRF_COOKIE_MAX_AGE,
        httponly=True,
        secure=secure,
        samesite="lax",
        path="/",
    )


def _get_origin(value: str) -> tuple[str, str, int] | None:
    try:
        parsed = urlsplit(value)
        scheme = parsed.scheme.lower()
        hostname = parsed.hostname
        port = parsed.port
    except ValueError:
        return None

    if scheme not in {"http", "https"} or not hostname:
        return None

    if parsed.username is not None or parsed.password is not None:
        return None

    if port is None:
        port = 443 if scheme == "https" else 80

    return scheme, hostname.rstrip(".").casefold(), port


def validate_request_origin(request: Request) -> None:
    expected_origin = _get_origin(str(request.base_url))

    received_origin = request.headers.get("origin")

    if received_origin is None:
        received_origin = request.headers.get("referer")

    if received_origin is None:
        return

    actual_origin = _get_origin(received_origin)

    if expected_origin is None or actual_origin != expected_origin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Origem da requisição não permitida.",
        )


def require_valid_csrf_token(
    request: Request,
    form_token: str | None,
    secret: str,
) -> None:
    validate_request_origin(request)

    cookie_token = request.cookies.get(CSRF_COOKIE_NAME)

    if not validate_csrf_token(form_token, cookie_token, secret):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Token CSRF inválido ou ausente.",
        )
