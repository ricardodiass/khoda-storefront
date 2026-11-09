from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app import main as main_module
from app.core.database import get_db
from app.main import app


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


def test_homepage_displays_category_links_and_images(storefront_client):
    client, _ = storefront_client

    response = client.get("/")

    assert response.status_code == 200

    for category_slug in ("calcados", "vestuario", "acessorios"):
        assert f"/catalogo?categoria={category_slug}" in response.text

    for image in (
        "hero-editorial.webp",
        "category-sneakers.webp",
        "category-clothing.webp",
        "category-accessories.webp",
    ):
        assert image in response.text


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
    )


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
        lambda database, category_slug, search: [],
    )

    response = client.get("/catalogo")

    assert response.status_code == 200
    assert "Estamos preparando nossa seleção." in response.text
    assert "Nenhum produto encontrado." not in response.text
