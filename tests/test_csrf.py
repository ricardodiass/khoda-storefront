from types import SimpleNamespace

import pytest
from fastapi import HTTPException, Response

from app.core.csrf import (
    CSRF_COOKIE_NAME,
    generate_csrf_token,
    get_or_create_csrf_token,
    set_csrf_cookie,
    validate_csrf_token,
    validate_request_origin,
    verify_csrf_token,
)

SECRET = "test-secret-key-with-at-least-32-characters"


def test_generated_token_has_valid_signature():
    token = generate_csrf_token(SECRET)

    assert verify_csrf_token(token, SECRET)


def test_generated_tokens_are_unique():
    first = generate_csrf_token(SECRET)
    second = generate_csrf_token(SECRET)

    assert first != second


def test_token_rejects_modified_signature():
    token = generate_csrf_token(SECRET)
    replacement = "A" if token[-1] != "A" else "B"
    modified_token = token[:-1] + replacement

    assert not verify_csrf_token(modified_token, SECRET)


def test_token_rejects_wrong_secret():
    token = generate_csrf_token(SECRET)

    assert not verify_csrf_token(
        token,
        "another-secret-key-with-at-least-32-characters",
    )


@pytest.mark.parametrize("token", [None, "", "invalid", "a.b", "á" * 87])
def test_token_rejects_malformed_values(token):
    assert not verify_csrf_token(token, SECRET)


def test_validation_accepts_matching_form_and_cookie_tokens():
    token = generate_csrf_token(SECRET)

    assert validate_csrf_token(token, token, SECRET)


def test_validation_rejects_different_form_and_cookie_tokens():
    form_token = generate_csrf_token(SECRET)
    cookie_token = generate_csrf_token(SECRET)

    assert not validate_csrf_token(form_token, cookie_token, SECRET)


def test_validation_rejects_unsigned_tokens():
    token = "A" * 43 + "." + "B" * 43

    assert not validate_csrf_token(token, token, SECRET)


def test_get_or_create_generates_token_without_cookie():
    request = SimpleNamespace(cookies={})

    token, created = get_or_create_csrf_token(request, SECRET)

    assert created is True
    assert verify_csrf_token(token, SECRET)


def test_get_or_create_reuses_valid_cookie():
    token = generate_csrf_token(SECRET)
    request = SimpleNamespace(cookies={CSRF_COOKIE_NAME: token})

    result, created = get_or_create_csrf_token(request, SECRET)

    assert result == token
    assert created is False


def test_get_or_create_replaces_invalid_cookie():
    request = SimpleNamespace(cookies={CSRF_COOKIE_NAME: "invalid"})

    token, created = get_or_create_csrf_token(request, SECRET)

    assert created is True
    assert verify_csrf_token(token, SECRET)


@pytest.mark.parametrize(
    "secure,expected",
    [(True, True), (False, False)],
)
def test_csrf_cookie_security_attributes(secure, expected):
    token = generate_csrf_token(SECRET)
    response = Response()

    set_csrf_cookie(response, token, secure)

    cookie_parts = [part.strip() for part in response.headers["set-cookie"].split(";")]
    cookie_name_value = cookie_parts[0]
    attributes = {part.lower() for part in cookie_parts[1:]}

    assert cookie_name_value == f"{CSRF_COOKIE_NAME}={token}"
    assert "httponly" in attributes
    assert "samesite=lax" in attributes
    assert "path=/" in attributes
    assert ("secure" in attributes) is expected
    assert "max-age=2592000" in attributes


def test_origin_accepts_case_insensitive_host_and_default_port():
    request = SimpleNamespace(
        base_url="https://shop.example:443/",
        headers={"origin": "https://SHOP.EXAMPLE"},
    )

    validate_request_origin(request)


def test_origin_uses_referer_when_origin_is_missing():
    request = SimpleNamespace(
        base_url="https://shop.example/",
        headers={"referer": "https://shop.example/carrinho?item=1"},
    )

    validate_request_origin(request)


@pytest.mark.parametrize(
    "value",
    [
        "https://attacker.example",
        "javascript:alert(1)",
        "https://shop.example:invalid",
        "https://user@shop.example",
    ],
)
def test_origin_rejects_external_or_malformed_referer(value):
    request = SimpleNamespace(
        base_url="https://shop.example/",
        headers={"referer": value},
    )

    with pytest.raises(HTTPException) as error:
        validate_request_origin(request)

    assert error.value.status_code == 403
