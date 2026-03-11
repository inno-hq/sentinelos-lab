"""Unit tests for Cart Service — session management, add/remove, health."""
import os, sys, pytest
from unittest.mock import AsyncMock, MagicMock, patch

os.environ["FAIL_REDIS"] = "false"
os.environ["LATENCY_MS"] = "0"
os.environ["ERROR_RATE"] = "0.0"
os.environ["REDIS_URL"] = "redis://localhost:6379"
os.environ["STORE_API_URL"] = "http://localhost:8001"

from fastapi.testclient import TestClient


@pytest.fixture
def client():
    """Create a test client with mocked Redis."""
    with patch("aioredis.from_url", new_callable=AsyncMock) as mock_redis_fn:
        mock_redis = AsyncMock()
        mock_redis_fn.return_value = mock_redis

        # Mock Redis operations
        mock_redis.get.return_value = '{"items": [{"product_id": 1, "name": "Widget", "price": 9.99, "quantity": 2}]}'
        mock_redis.set.return_value = True
        mock_redis.delete.return_value = True
        mock_redis.ping.return_value = True

        from app import app
        import app as app_module
        app_module.redis = mock_redis

        yield TestClient(app)


class TestHealth:
    def test_health(self, client):
        resp = client.get("/health")
        assert resp.status_code == 200
        assert resp.json()["service"] == "cart-service"

    def test_metrics(self, client):
        resp = client.get("/metrics")
        assert resp.status_code == 200
        assert "http_requests_total" in resp.text


class TestCart:
    def test_get_cart(self, client):
        resp = client.get("/cart/session-123")
        assert resp.status_code == 200
        data = resp.json()
        assert "items" in data

    def test_add_to_cart(self, client):
        resp = client.post("/cart/session-123/add", json={
            "product_id": 1, "name": "Widget", "price": 9.99, "quantity": 1
        })
        assert resp.status_code == 200

    def test_remove_from_cart(self, client):
        resp = client.delete("/cart/session-123/remove?product_id=1")
        assert resp.status_code == 200
