from typing import Annotated
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.csrf import (
    get_or_create_csrf_token,
    require_valid_csrf_token,
    set_csrf_cookie,
)
from app.core.database import get_db
from app.modules.cart.services import (
    CART_TTL,
    CartError,
    add_cart_item,
    calculate_cart_subtotal,
    create_cart,
    generate_cart_token,
    get_active_cart,
    list_cart_items,
    remove_cart_item,
    update_cart_item_quantity,
)

router = APIRouter(tags=["Cart"])
templates = Jinja2Templates(directory="app/templates")

CART_COOKIE_NAME = "khoda_cart"
DatabaseDep = Annotated[Session, Depends(get_db)]


def _get_or_create_cart(
    request: Request,
    database: Session,
):
    token = request.cookies.get(CART_COOKIE_NAME)
    cart = get_active_cart(database, token)

    if cart is not None:
        return cart, token, False

    token = generate_cart_token()
    cart = create_cart(database, token)

    return cart, token, True


def _set_cart_cookie(response: RedirectResponse, token: str) -> None:
    response.set_cookie(
        key=CART_COOKIE_NAME,
        value=token,
        max_age=int(CART_TTL.total_seconds()),
        httponly=True,
        secure=settings.app_environment == "production",
        samesite="lax",
        path="/",
    )


def _redirect_with_error(message: str) -> RedirectResponse:
    return RedirectResponse(
        url=f"/carrinho?erro={quote(message)}",
        status_code=303,
    )


@router.get("/carrinho", name="cart_page")
def cart_page(
    request: Request,
    database: DatabaseDep,
):
    token = request.cookies.get(CART_COOKIE_NAME)
    cart = get_active_cart(database, token)

    if token and cart is None:
        database.commit()

    items = list_cart_items(database, cart.id) if cart else []

    csrf_token, csrf_cookie_created = get_or_create_csrf_token(
        request,
        settings.csrf_secret_key.get_secret_value(),
    )

    response = templates.TemplateResponse(
        request=request,
        name="cart.html",
        context={
            "request": request,
            "items": items,
            "subtotal": calculate_cart_subtotal(items),
            "error": request.query_params.get("erro"),
            "csrf_token": csrf_token,
        },
    )

    if csrf_cookie_created:
        set_csrf_cookie(
            response,
            csrf_token,
            settings.app_environment == "production",
        )

    return response


@router.post("/carrinho/itens", name="cart_add_item")
def cart_add_item(
    request: Request,
    database: DatabaseDep,
    variant_id: Annotated[UUID, Form()],
    quantity: Annotated[int, Form()] = 1,
    csrf_token: Annotated[str | None, Form()] = None,
):
    require_valid_csrf_token(
        request,
        csrf_token,
        settings.csrf_secret_key.get_secret_value(),
    )
    try:
        cart, token, created = _get_or_create_cart(request, database)

        add_cart_item(
            database,
            cart.id,
            variant_id,
            quantity,
        )

        database.commit()
    except CartError as exc:
        database.rollback()
        return _redirect_with_error(str(exc))
    except Exception:
        database.rollback()
        raise

    response = RedirectResponse("/carrinho", status_code=303)

    if created:
        _set_cart_cookie(response, token)

    return response


@router.post(
    "/carrinho/itens/{item_id}/quantidade",
    name="cart_update_item",
)
def cart_update_item(
    request: Request,
    item_id: UUID,
    database: DatabaseDep,
    quantity: Annotated[int, Form()],
    csrf_token: Annotated[str | None, Form()] = None,
):
    require_valid_csrf_token(
        request,
        csrf_token,
        settings.csrf_secret_key.get_secret_value(),
    )
    token = request.cookies.get(CART_COOKIE_NAME)
    cart = get_active_cart(database, token)

    if cart is None:
        database.commit()
        return _redirect_with_error("Carrinho não encontrado ou expirado.")

    try:
        update_cart_item_quantity(
            database,
            cart.id,
            item_id,
            quantity,
        )
        database.commit()
    except CartError as exc:
        database.rollback()
        return _redirect_with_error(str(exc))
    except Exception:
        database.rollback()
        raise

    return RedirectResponse("/carrinho", status_code=303)


@router.post(
    "/carrinho/itens/{item_id}/remover",
    name="cart_remove_item",
)
def cart_remove_item(
    request: Request,
    item_id: UUID,
    database: DatabaseDep,
    csrf_token: Annotated[str | None, Form()] = None,
):
    require_valid_csrf_token(
        request,
        csrf_token,
        settings.csrf_secret_key.get_secret_value(),
    )
    token = request.cookies.get(CART_COOKIE_NAME)
    cart = get_active_cart(database, token)

    if cart is None:
        database.commit()
        return _redirect_with_error("Carrinho não encontrado ou expirado.")

    try:
        remove_cart_item(database, cart.id, item_id)
        database.commit()
    except CartError as exc:
        database.rollback()
        return _redirect_with_error(str(exc))
    except Exception:
        database.rollback()
        raise

    return RedirectResponse("/carrinho", status_code=303)
