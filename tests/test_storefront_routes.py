import re
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app import main as main_module
from app.core.database import get_db
from app.main import app
from app.modules.catalog import media_routes


def assert_shared_footer(html):
    assert 'class="site-footer" id="contato"' in html
    assert 'href="http://testserver/"' in html
    assert "Estilo em movimento." in html
    assert "TODOS OS DIREITOS RESERVADOS." in html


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


def assert_shared_header(html):
    expected_links = (
        'href="http://testserver/"',
        'href="http://testserver/catalogo"',
        'href="http://testserver/#sobre"',
        'href="http://testserver/carrinho"',
        'href="http://testserver/#contato"',
    )

    for link in expected_links:
        assert link in html

    assert 'aria-label="Navegação principal"' in html
    assert 'class="mobile-cart-link"' in html
    assert '<details class="mobile-menu">' in html
    assert '<summary aria-label="Abrir ou fechar menu">' in html
    assert '<nav class="mobile-menu-panel" aria-label="Navegação móvel">' in html
    assert "↗\ufe0e" in html
    assert re.search(r"[↗←](?!\ufe0e)", html) is None


@pytest.fixture
def storefront_client():
    database = MagicMock()
    previous = app.dependency_overrides.copy()

    def override_database():
        yield database

    app.dependency_overrides[get_db] = override_database

    try:
        with TestClient(app) as client:
            yield client, database
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)


def test_static_assets_use_correct_content_type_and_cache_headers(
    storefront_client,
):
    client, _ = storefront_client

    response = client.get("/static/images/hero-editorial.webp")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("image/webp")
    assert response.headers["cache-control"] == (
        "public, max-age=3600, must-revalidate"
    )
    assert "etag" in response.headers

    css_response = client.get("/static/css/storefront.css")

    assert css_response.status_code == 200
    assert css_response.headers["content-type"].startswith("text/css")
    assert "@import" not in css_response.text
    assert css_response.headers["cache-control"] == (
        "public, max-age=3600, must-revalidate"
    )


def test_homepage_displays_category_links_and_images(storefront_client):
    client, _ = storefront_client

    response = client.get("/")

    assert response.status_code == 200
    assert 'property="og:site_name" content="Khoda"' in response.text
    assert 'property="og:title" content="Khoda | Estilo em movimento"' in response.text
    assert 'name="twitter:card" content="summary"' in response.text
    assert_skip_link(response.text)
    assert_shared_header(response.text)
    assert_shared_footer(response.text)

    for category_slug in ("calcados", "vestuario", "acessorios"):
        assert f"/catalogo?categoria={category_slug}" in response.text

    assert response.text.count("↗\ufe0e") == 6

    for image in (
        "hero-editorial.webp",
        "category-sneakers.webp",
        "category-clothing.webp",
        "category-accessories.webp",
    ):
        assert image in response.text

    assert response.text.count('width="627"') == 4
    assert response.text.count('height="627"') == 4


@pytest.mark.parametrize(
    "category_slug",
    ["calcados", "vestuario", "acessorios"],
)
def test_catalog_filters_by_category(
    storefront_client,
    monkeypatch,
    category_slug,
):
    client, database = storefront_client
    products_query = MagicMock(return_value=[])

    monkeypatch.setattr(
        main_module,
        "list_active_categories",
        lambda database: [],
    )
    monkeypatch.setattr(
        main_module,
        "list_public_products",
        products_query,
    )

    response = client.get(
        "/catalogo",
        params={"categoria": category_slug},
    )

    assert response.status_code == 200
    assert "Nenhum produto encontrado." in response.text
    assert "Limpar filtros" in response.text

    products_query.assert_called_once_with(
        database,
        category_slug=category_slug,
        search=None,
        sort_by="recentes",
    )


def test_catalog_applies_category_and_search_filters(
    storefront_client,
    monkeypatch,
):
    client, database = storefront_client
    products_query = MagicMock(return_value=[])

    monkeypatch.setattr(
        main_module,
        "list_active_categories",
        lambda database: [],
    )
    monkeypatch.setattr(
        main_module,
        "list_public_products",
        products_query,
    )

    response = client.get(
        "/catalogo",
        params={
            "categoria": "calcados",
            "busca": "tenis",
        },
    )

    assert response.status_code == 200

    products_query.assert_called_once_with(
        database,
        category_slug="calcados",
        search="tenis",
        sort_by="recentes",
    )


@pytest.mark.parametrize(
    ("requested_order", "expected_order"),
    [
        ("recentes", "recentes"),
        ("nome", "nome"),
        ("menor_preco", "menor_preco"),
        ("maior_preco", "maior_preco"),
        ("invalido", "recentes"),
    ],
)
def test_catalog_applies_ordering_and_falls_back(
    storefront_client,
    monkeypatch,
    requested_order,
    expected_order,
):
    client, database = storefront_client
    products_query = MagicMock(return_value=[])

    monkeypatch.setattr(
        main_module,
        "list_active_categories",
        lambda database: [],
    )
    monkeypatch.setattr(
        main_module,
        "list_public_products",
        products_query,
    )

    response = client.get(
        "/catalogo",
        params={"ordem": requested_order},
    )

    assert response.status_code == 200
    products_query.assert_called_once_with(
        database,
        category_slug=None,
        search=None,
        sort_by=expected_order,
    )
    assert f'<option value="{expected_order}" selected>' in response.text


def test_catalog_without_filters_displays_empty_state(
    storefront_client,
    monkeypatch,
):
    client, database = storefront_client

    monkeypatch.setattr(
        main_module,
        "list_active_categories",
        lambda database: [],
    )
    monkeypatch.setattr(
        main_module,
        "list_public_products",
        lambda database, category_slug, search, sort_by: [],
    )

    response = client.get("/catalogo")

    assert response.status_code == 200
    assert (
        '<meta name="description" content="Explore o catálogo de produtos da Khoda.">'
        in response.text
    )
    assert 'property="og:title" content="Catálogo | Khoda"' in response.text
    assert (
        'property="og:description" content="Explore o catálogo de produtos da Khoda."'
        in response.text
    )
    assert 'name="twitter:card" content="summary"' in response.text
    assert_skip_link(response.text)
    assert_shared_header(response.text)
    assert_shared_footer(response.text)
    assert "Estamos preparando nossa seleção." in response.text
    assert "Nenhum produto encontrado." not in response.text


def test_catalog_product_media_links_to_product_page(
    storefront_client,
    monkeypatch,
):
    client, database = storefront_client
    product = SimpleNamespace(
        slug="tenis-demonstrativo",
        name="Tênis Demonstrativo",
        brand=SimpleNamespace(name="Khoda Studio"),
        category=SimpleNamespace(name="Calçados"),
        short_description="Descrição de teste.",
    )

    monkeypatch.setattr(
        main_module,
        "list_active_categories",
        lambda database: [],
    )
    monkeypatch.setattr(
        main_module,
        "list_public_products",
        lambda database, category_slug, search, sort_by: [
            (product, Decimal("299.90")),
        ],
    )

    response = client.get("/catalogo")

    assert response.status_code == 200
    assert 'href="http://testserver/produto/tenis-demonstrativo"' in response.text
    assert 'aria-label="Ver Tênis Demonstrativo"' in response.text
    assert 'class="catalog-product-media-link"' in response.text
    assert "KHODA / PRODUCT" in response.text
    assert "IMAGEM EM PREPARAÇÃO" in response.text
    assert "Tênis Demonstrativo" in response.text
    assert "A partir de R$ 299,90" in response.text


def test_homepage_response_uses_gzip(storefront_client):
    client, _ = storefront_client

    response = client.get(
        "/",
        headers={"Accept-Encoding": "gzip"},
    )

    assert response.status_code == 200
    assert response.headers.get("content-encoding") == "gzip"
    assert "accept-encoding" in response.headers.get("vary", "").lower()
    assert "<!DOCTYPE html>" in response.text


def test_css_response_uses_gzip(storefront_client):
    client, _ = storefront_client

    response = client.get(
        "/static/css/storefront.css",
        headers={"Accept-Encoding": "gzip"},
    )

    assert response.status_code == 200
    assert response.headers.get("content-encoding") == "gzip"
    assert response.headers["content-type"].startswith("text/css")
    assert response.headers["cache-control"] == (
        "public, max-age=3600, must-revalidate"
    )


def test_webp_images_are_not_recompressed(storefront_client):
    client, _ = storefront_client

    response = client.get(
        "/static/images/hero-editorial.webp",
        headers={"Accept-Encoding": "gzip"},
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("image/webp")
    assert "content-encoding" not in response.headers
    assert response.headers["cache-control"] == (
        "public, max-age=3600, must-revalidate"
    )


def test_product_media_route_streams_verified_webp(
    storefront_client,
    monkeypatch,
):
    client, database = storefront_client
    image_id = "550e8400-e29b-41d4-a716-446655440000"
    digest = "a" * 64

    image_record = SimpleNamespace(
        storage_key="catalog/khoda-admin/product:1/images/photo.webp",
        media_type="image/webp",
        size_bytes=4,
        sha256=digest,
    )
    database.scalar.return_value = image_record

    class FakeBody:
        def __init__(self):
            self.closed = False

        def iter_chunks(self, chunk_size):
            assert chunk_size == 64 * 1024
            yield b"web"
            yield b"p"

        def close(self):
            self.closed = True

    body = FakeBody()

    monkeypatch.setattr(
        media_routes,
        "get_product_image",
        lambda storage_key: {
            "Body": body,
            "ContentLength": 4,
            "ContentType": "image/webp",
            "Metadata": {"sha256": digest},
        },
    )

    response = client.get(f"/media/products/{image_id}")

    assert response.status_code == 200
    assert response.content == b"webp"
    assert response.headers["content-type"].startswith("image/webp")
    assert response.headers["content-length"] == "4"
    assert response.headers["cache-control"] == (
        "public, max-age=3600, must-revalidate"
    )
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["etag"] == f'"{digest}"'
    assert body.closed is True


def test_product_media_route_hides_missing_or_unpublished_products(
    storefront_client,
    monkeypatch,
):
    client, database = storefront_client
    database.scalar.return_value = None
    get_image = MagicMock()

    monkeypatch.setattr(media_routes, "get_product_image", get_image)

    response = client.get(
        "/media/products/550e8400-e29b-41d4-a716-446655440000"
    )

    assert response.status_code == 404
    get_image.assert_not_called()


def test_product_media_route_returns_503_when_storage_is_unavailable(
    storefront_client,
    monkeypatch,
):
    client, database = storefront_client
    database.scalar.return_value = SimpleNamespace(
        storage_key="catalog/khoda-admin/product:1/images/photo.webp",
        media_type="image/webp",
        size_bytes=4,
        sha256="a" * 64,
    )

    def storage_unavailable(_storage_key):
        raise media_routes.ObjectStorageUnavailable()

    monkeypatch.setattr(
        media_routes,
        "get_product_image",
        storage_unavailable,
    )

    response = client.get(
        "/media/products/550e8400-e29b-41d4-a716-446655440000"
    )

    assert response.status_code == 503
    assert response.headers["retry-after"] == "60"
