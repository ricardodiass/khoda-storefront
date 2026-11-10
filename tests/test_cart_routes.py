import re
import uuid
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app.core.csrf import CSRF_COOKIE_NAME, generate_csrf_token
from app.core.database import get_db
from app.main import app
from app.modules.cart import routes as cart_routes


def assert_skip_link(html):
    assert (
        '<a class="skip-link" href="#main-content">Pular para o conteúdo</a>'
    ) in html
    assert 'id="main-content" tabindex="-1"' in html
    assert ('<link rel="preconnect" href="https://fonts.googleapis.com">') in html
    assert (
        '<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>'
    ) in html
    assert "fonts.googleapis.com/css2?family=DM+Sans" in html


TEST_CSRF_TOKEN = generate_csrf_token(
    cart_routes.settings.csrf_secret_key.get_secret_value()
)


@pytest.fixture
def cart_client():
    database = MagicMock()
    previous = app.dependency_overrides.copy()

    def override_database():
        yield database

    app.dependency_overrides[get_db] = override_database

    with TestClient(app) as client:
        client.cookies.set(CSRF_COOKIE_NAME, TEST_CSRF_TOKEN)
        yield client, database

    app.dependency_overrides.clear()
    app.dependency_overrides.update(previous)


def test_cart_page_displays_empty_cart(cart_client, monkeypatch):
    client, database = cart_client

    monkeypatch.setattr(
        cart_routes,
        "get_active_cart",
        lambda database, token: None,
    )

    response = client.get("/carrinho")

    assert response.status_code == 200
    assert '<meta name="robots" content="noindex, nofollow">' in response.text
    assert_skip_link(response.text)
    assert 'aria-label="Navegação principal"' in response.text
    for link in (
        'href="http://testserver/"',
        'href="http://testserver/catalogo"',
        'href="http://testserver/#sobre"',
        'href="http://testserver/carrinho"',
        'href="http://testserver/#contato"',
    ):
        assert link in response.text
    assert 'class="site-footer" id="contato"' in response.text
    assert "TODOS OS DIREITOS RESERVADOS." in response.text
    assert "Seu carrinho está vazio." in response.text
    assert "Explorar produtos" in response.text
    assert response.text.count("↗\ufe0e") == 3
    assert re.search(r"[↗←](?!\ufe0e)", response.text) is None


def test_add_item_creates_cart_and_sets_cookie(cart_client, monkeypatch):
    client, database = cart_client
    cart = SimpleNamespace(id=uuid.uuid4())
    variant_id = uuid.uuid4()
    add_item = MagicMock()

    monkeypatch.setattr(
        cart_routes,
        "_get_or_create_cart",
        lambda request, database: (cart, "test-cart-token", True),
    )
    monkeypatch.setattr(cart_routes, "add_cart_item", add_item)

    response = client.post(
        "/carrinho/itens",
        data={
            "variant_id": str(variant_id),
            "quantity": "2",
            "csrf_token": TEST_CSRF_TOKEN,
        },
        headers={"Origin": "http://testserver"},
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert response.headers["location"] == "/carrinho"

    cookie = response.headers["set-cookie"]
    assert "khoda_cart=test-cart-token" in cookie
    assert "httponly" in cookie.lower()
    assert "samesite=lax" in cookie.lower()
    assert "max-age=2592000" in cookie.lower()
    assert "secure" not in cookie.lower()

    add_item.assert_called_once_with(
        database,
        cart.id,
        variant_id,
        2,
    )
    database.commit.assert_called_once()


def test_add_item_rejects_unavailable_product(cart_client, monkeypatch):
    from app.modules.cart.services import CartProductUnavailableError

    client, database = cart_client
    cart = SimpleNamespace(id=uuid.uuid4())

    monkeypatch.setattr(
        cart_routes,
        "_get_or_create_cart",
        lambda request, database: (cart, "test-token", True),
    )
    monkeypatch.setattr(
        cart_routes,
        "add_cart_item",
        MagicMock(side_effect=CartProductUnavailableError("Produto indisponível.")),
    )

    response = client.post(
        "/carrinho/itens",
        data={
            "variant_id": str(uuid.uuid4()),
            "quantity": "1",
            "csrf_token": TEST_CSRF_TOKEN,
        },
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert response.headers["location"].startswith("/carrinho?erro=")
    database.rollback.assert_called_once()
    database.commit.assert_not_called()
    assert "set-cookie" not in response.headers


def test_update_cart_item_quantity_success(cart_client, monkeypatch):
    client, database = cart_client
    cart = SimpleNamespace(id=uuid.uuid4())
    item_id = uuid.uuid4()
    update_item = MagicMock()

    client.cookies.set(cart_routes.CART_COOKIE_NAME, "existing-token")

    monkeypatch.setattr(
        cart_routes,
        "get_active_cart",
        lambda database, token: cart,
    )
    monkeypatch.setattr(
        cart_routes,
        "update_cart_item_quantity",
        update_item,
    )

    response = client.post(
        f"/carrinho/itens/{item_id}/quantidade",
        data={"quantity": "4", "csrf_token": TEST_CSRF_TOKEN},
        headers={"Origin": "http://testserver"},
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert response.headers["location"] == "/carrinho"

    update_item.assert_called_once_with(
        database,
        cart.id,
        item_id,
        4,
    )
    database.commit.assert_called_once()


def test_update_cart_item_quantity_rolls_back_on_error(
    cart_client,
    monkeypatch,
):
    from app.modules.cart.services import CartQuantityError

    client, database = cart_client
    cart = SimpleNamespace(id=uuid.uuid4())

    client.cookies.set(cart_routes.CART_COOKIE_NAME, "existing-token")

    monkeypatch.setattr(
        cart_routes,
        "get_active_cart",
        lambda database, token: cart,
    )
    monkeypatch.setattr(
        cart_routes,
        "update_cart_item_quantity",
        MagicMock(side_effect=CartQuantityError("Quantidade inválida.")),
    )

    response = client.post(
        f"/carrinho/itens/{uuid.uuid4()}/quantidade",
        data={"quantity": "100", "csrf_token": TEST_CSRF_TOKEN},
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert response.headers["location"].startswith("/carrinho?erro=")
    database.rollback.assert_called_once()
    database.commit.assert_not_called()


def test_remove_cart_item_success(cart_client, monkeypatch):
    client, database = cart_client
    cart = SimpleNamespace(id=uuid.uuid4())
    item_id = uuid.uuid4()
    remove_item = MagicMock()

    client.cookies.set(cart_routes.CART_COOKIE_NAME, "existing-token")

    monkeypatch.setattr(
        cart_routes,
        "get_active_cart",
        lambda database, token: cart,
    )
    monkeypatch.setattr(
        cart_routes,
        "remove_cart_item",
        remove_item,
    )

    response = client.post(
        f"/carrinho/itens/{item_id}/remover",
        data={"csrf_token": TEST_CSRF_TOKEN},
        headers={"Referer": "http://testserver/carrinho"},
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert response.headers["location"] == "/carrinho"

    remove_item.assert_called_once_with(
        database,
        cart.id,
        item_id,
    )
    database.commit.assert_called_once()


def test_update_item_rejects_missing_cart(cart_client, monkeypatch):
    client, database = cart_client

    client.cookies.set(cart_routes.CART_COOKIE_NAME, "unknown-token")

    monkeypatch.setattr(
        cart_routes,
        "get_active_cart",
        lambda database, token: None,
    )

    response = client.post(
        f"/carrinho/itens/{uuid.uuid4()}/quantidade",
        data={"quantity": "2", "csrf_token": TEST_CSRF_TOKEN},
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert response.headers["location"].startswith("/carrinho?erro=")
    database.commit.assert_called_once()


def test_cart_page_displays_item_and_calculated_subtotal(
    cart_client,
    monkeypatch,
):
    client, database = cart_client
    cart = SimpleNamespace(id=uuid.uuid4())

    item = SimpleNamespace(
        id=uuid.uuid4(),
        quantity=2,
        is_available=True,
        variant=SimpleNamespace(
            product=SimpleNamespace(name="Tenis Demonstrativo"),
            size_system="BR",
            size_value=Decimal("42.00"),
            color="Preto",
            price=Decimal("199.90"),
        ),
    )

    monkeypatch.setattr(
        cart_routes,
        "get_active_cart",
        lambda database, token: cart,
    )
    monkeypatch.setattr(
        cart_routes,
        "list_cart_items",
        lambda database, cart_id: [item],
    )

    response = client.get("/carrinho")

    assert response.status_code == 200
    assert "Tenis Demonstrativo" in response.text
    assert "Preto" in response.text
    assert "42.00" in response.text
    assert "399,80" in response.text
    assert "Atualizar" in response.text
    assert "Remover" in response.text
    assert f'value="{TEST_CSRF_TOKEN}"' in response.text


def test_cart_page_displays_unavailable_product_without_subtotal(
    cart_client,
    monkeypatch,
):
    client, database = cart_client
    cart = SimpleNamespace(id=uuid.uuid4())

    item = SimpleNamespace(
        id=uuid.uuid4(),
        quantity=3,
        is_available=False,
        variant=SimpleNamespace(
            product=SimpleNamespace(name="Produto Indisponível"),
            size_system="BR",
            size_value=Decimal("40.00"),
            color="Preto",
            price=Decimal("149.90"),
        ),
    )

    monkeypatch.setattr(
        cart_routes,
        "get_active_cart",
        lambda database, token: cart,
    )
    monkeypatch.setattr(
        cart_routes,
        "list_cart_items",
        lambda database, cart_id: [item],
    )

    response = client.get("/carrinho")

    assert response.status_code == 200
    assert "Produto Indisponível" in response.text
    assert "Este produto não está mais disponível para venda." in response.text
    assert "Você pode reduzir a quantidade ou removê-lo." in response.text
    assert 'max="3"' in response.text
    assert 'value="3"' in response.text
    assert "Indisponível" in response.text
    assert "0,00" in response.text
    assert "Remover" in response.text
    assert "149,90" not in response.text


@pytest.mark.parametrize("action", ["add", "update", "remove"])
@pytest.mark.parametrize(
    "submitted_token",
    [None, "A" * 87],
    ids=["missing-token", "invalid-token"],
)
def test_cart_mutations_reject_invalid_csrf_token(
    cart_client,
    action,
    submitted_token,
):
    client, database = cart_client

    if action == "add":
        url = "/carrinho/itens"
        data = {
            "variant_id": str(uuid.uuid4()),
            "quantity": "1",
        }
    elif action == "update":
        url = f"/carrinho/itens/{uuid.uuid4()}/quantidade"
        data = {"quantity": "1"}
    else:
        url = f"/carrinho/itens/{uuid.uuid4()}/remover"
        data = {}

    if submitted_token is not None:
        data["csrf_token"] = submitted_token

    response = client.post(url, data=data, follow_redirects=False)

    assert response.status_code == 403
    assert response.json()["detail"] == "Token CSRF inválido ou ausente."
    database.commit.assert_not_called()
    database.rollback.assert_not_called()


def test_product_page_displays_purchase_form(monkeypatch):

    product = SimpleNamespace(
        name="Tenis Demonstrativo",
        slug="tenis-demonstrativo",
        short_description="Design contemporaneo.",
        description="Produto de demonstracao.",
        brand=SimpleNamespace(name="Khoda Studio"),
        category=SimpleNamespace(name="Tenis"),
    )

    variant_id = uuid.uuid4()
    variants = [
        SimpleNamespace(
            id=variant_id,
            size_system="BR",
            size_value=Decimal("42.00"),
            color="Preto",
            price=Decimal("299.90"),
        )
    ]

    monkeypatch.setattr(
        "app.main.get_public_product",
        lambda database, slug: (product, variants),
    )

    with TestClient(app) as client:
        response = client.get("/produto/tenis-demonstrativo")

    assert response.status_code == 200
    assert '<meta name="description" content="Design contemporaneo.">' in response.text
    assert 'property="og:title" content="Tenis Demonstrativo | Khoda"' in response.text
    assert 'property="og:description" content="Design contemporaneo."' in response.text
    assert 'name="twitter:title" content="Tenis Demonstrativo | Khoda"' in response.text
    assert_skip_link(response.text)
    assert 'aria-label="Navegação principal"' in response.text
    for link in (
        'href="http://testserver/"',
        'href="http://testserver/catalogo"',
        'href="http://testserver/#sobre"',
        'href="http://testserver/carrinho"',
        'href="http://testserver/#contato"',
    ):
        assert link in response.text
    assert 'class="site-footer" id="contato"' in response.text
    assert "TODOS OS DIREITOS RESERVADOS." in response.text
    assert "Tenis Demonstrativo" in response.text
    assert 'action="/carrinho/itens"' in response.text
    assert 'name="variant_id"' in response.text
    assert str(variant_id) in response.text
    assert "Adicionar ao carrinho" in response.text
    assert "←\ufe0e" in response.text
    assert re.search(r"[↗←](?!\ufe0e)", response.text) is None
    assert 'name="csrf_token"' in response.text
    assert CSRF_COOKIE_NAME in response.headers.get("set-cookie", "")


@pytest.mark.parametrize("action", ["add", "update", "remove"])
@pytest.mark.parametrize(
    "header,value",
    [
        ("Origin", "https://attacker.example"),
        ("Referer", "https://attacker.example/page"),
    ],
    ids=["external-origin", "external-referer"],
)
def test_cart_mutations_reject_external_origins(
    cart_client,
    action,
    header,
    value,
):
    client, database = cart_client

    if action == "add":
        url = "/carrinho/itens"
        data = {
            "variant_id": str(uuid.uuid4()),
            "quantity": "1",
            "csrf_token": TEST_CSRF_TOKEN,
        }
    elif action == "update":
        url = f"/carrinho/itens/{uuid.uuid4()}/quantidade"
        data = {"quantity": "1", "csrf_token": TEST_CSRF_TOKEN}
    else:
        url = f"/carrinho/itens/{uuid.uuid4()}/remover"
        data = {"csrf_token": TEST_CSRF_TOKEN}

    response = client.post(
        url,
        data=data,
        headers={header: value},
        follow_redirects=False,
    )

    assert response.status_code == 403
    assert response.json()["detail"] == "Origem da requisição não permitida."
    database.commit.assert_not_called()
    database.rollback.assert_not_called()
