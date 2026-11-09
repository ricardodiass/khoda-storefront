from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_returns_success():
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": "khoda-storefront",
    }


def test_readiness_confirms_database_connection():
    response = client.get("/health/ready")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "database": "connected",
    }


def test_robots_txt_allows_storefront_and_excludes_health_routes():
    response = client.get("/robots.txt")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")

    expected = """User-agent: *
Allow: /
Disallow: /health
"""

    assert response.text == expected
    assert "Disallow: /carrinho" not in response.text
