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
