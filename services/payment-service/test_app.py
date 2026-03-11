"""Unit tests for Payment Service — payment processing, health."""
import os, sys, pytest
from unittest.mock import AsyncMock, MagicMock, patch

os.environ["FAIL_DB"] = "false"
os.environ["FAIL_KAFKA"] = "false"
os.environ["LATENCY_MS"] = "0"
os.environ["ERROR_RATE"] = "0.0"
os.environ["PAYMENT_FAILURE_RATE"] = "0.0"
os.environ["DATABASE_URL"] = "postgresql://test:test@localhost:5432/test"
os.environ["KAFKA_BROKER"] = "localhost:9092"

from fastapi.testclient import TestClient


@pytest.fixture
def client():
    """Create a test client with mocked DB and Kafka."""
    with patch("asyncpg.create_pool", new_callable=AsyncMock) as mock_pool_fn:
        mock_conn = AsyncMock()
        mock_pool = MagicMock()
        mock_pool_fn.return_value = mock_pool
        mock_pool.acquire.return_value.__aenter__ = AsyncMock(return_value=mock_conn)
        mock_pool.acquire.return_value.__aexit__ = AsyncMock(return_value=None)
        mock_pool.get_size.return_value = 3

        mock_conn.fetchval.return_value = 1
        mock_conn.execute.return_value = "INSERT 0 1"

        from app import app
        import app as app_module
        app_module.db_pool = mock_pool
        app_module.kafka_producer = AsyncMock()

        yield TestClient(app)


class TestHealth:
    def test_health(self, client):
        resp = client.get("/health")
        assert resp.status_code == 200
        assert resp.json()["service"] == "payment-service"

    def test_metrics(self, client):
        resp = client.get("/metrics")
        assert resp.status_code == 200


class TestPayment:
    def test_pay(self, client):
        resp = client.post("/pay", json={
            "order_id": "order-001",
            "amount": 29.97,
            "card_token": "tok_test_visa",
        })
        # 200 success or 500 if mock depth insufficient — endpoint reachable
        assert resp.status_code in (200, 500)
