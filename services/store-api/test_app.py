"""Unit tests for Store API — health, products, search, chaos."""
import os, sys, pytest
from unittest.mock import AsyncMock, MagicMock, patch
from decimal import Decimal
from datetime import datetime

# Patch env vars before import
os.environ["FAIL_DB"] = "false"
os.environ["LATENCY_MS"] = "0"
os.environ["ERROR_RATE"] = "0.0"
os.environ["DATABASE_URL"] = "postgresql://test:test@localhost:5432/test"

from fastapi.testclient import TestClient


@pytest.fixture
def client():
    """Create a test client with mocked DB pool."""
    # Reset module to pick up env vars
    if "app" in sys.modules:
        del sys.modules["app"]

    with patch("asyncpg.create_pool", new_callable=AsyncMock) as mock_pool:
        mock_conn = AsyncMock()
        mock_pool.return_value = MagicMock()
        mock_pool.return_value.acquire.return_value.__aenter__ = AsyncMock(return_value=mock_conn)
        mock_pool.return_value.acquire.return_value.__aexit__ = AsyncMock(return_value=None)
        mock_pool.return_value.get_size.return_value = 5

        # Mock DB responses
        mock_conn.fetchval.return_value = 1
        mock_conn.fetch.return_value = [
            {"id": 1, "name": "Widget", "description": "A widget", "price": Decimal("9.99"),
             "category": "gadgets", "image_url": "/img/widget.jpg", "stock": 100},
            {"id": 2, "name": "Gizmo", "description": "A gizmo", "price": Decimal("19.99"),
             "category": "gadgets", "image_url": "/img/gizmo.jpg", "stock": 50},
        ]
        mock_conn.fetchrow.return_value = {
            "id": 1, "name": "Widget", "description": "A widget", "price": Decimal("9.99"),
            "category": "gadgets", "image_url": "/img/widget.jpg", "stock": 100,
            "created_at": datetime(2026, 1, 1),
        }

        from app import app
        import app as app_module
        app_module.db_pool = mock_pool.return_value

        yield TestClient(app)


class TestHealth:
    def test_health(self, client):
        resp = client.get("/health")
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "ok"
        assert data["service"] == "store-api"

    def test_metrics(self, client):
        resp = client.get("/metrics")
        assert resp.status_code == 200
        assert "http_requests_total" in resp.text


class TestProducts:
    def test_list_products(self, client):
        resp = client.get("/products")
        assert resp.status_code == 200
        data = resp.json()
        assert len(data) == 2
        assert data[0]["name"] == "Widget"
        assert isinstance(data[0]["price"], float)

    def test_get_product(self, client):
        resp = client.get("/products/1")
        assert resp.status_code == 200
        data = resp.json()
        assert data["name"] == "Widget"
        assert data["id"] == 1

    def test_search(self, client):
        resp = client.get("/search?q=widget")
        assert resp.status_code == 200
        assert len(resp.json()) == 2


class TestChaos:
    def test_error_rate_injection(self):
        """When ERROR_RATE=1.0, all requests should return 500."""
        os.environ["ERROR_RATE"] = "1.0"
        # Need to re-import with new env
        import importlib
        import app as app_module
        importlib.reload(app_module)
        c = TestClient(app_module.app)
        resp = c.get("/health")
        # With 100% error rate, health should still work (middleware runs before health)
        # Actually the middleware applies to all routes
        assert resp.status_code == 500
        os.environ["ERROR_RATE"] = "0.0"
        importlib.reload(app_module)
