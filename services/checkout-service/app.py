"""Checkout Service — Order processing with Kafka event publishing."""

import os, json, random, asyncio, logging, uuid
from contextlib import asynccontextmanager
from decimal import Decimal
from datetime import datetime

import asyncpg
import httpx
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from starlette.responses import Response
from pydantic import BaseModel
from prometheus_client import Counter, Histogram, generate_latest, CONTENT_TYPE_LATEST

# ── Config ───────────────────────────────────────────────────────
DB_DSN            = os.getenv("DATABASE_URL", "postgresql://postgres:labpass@lab-pg:5432/ecommerce")
CART_SERVICE_URL  = os.getenv("CART_SERVICE_URL", "http://cart-service:8002")
PAYMENT_SVC_URL   = os.getenv("PAYMENT_SERVICE_URL", "http://payment-service:8004")
KAFKA_BROKER      = os.getenv("KAFKA_BROKER", "lab-redpanda:9092")
LATENCY_MS        = int(os.getenv("LATENCY_MS", "0"))
ERROR_RATE        = float(os.getenv("ERROR_RATE", "0.0"))
FAIL_DB           = os.getenv("FAIL_DB", "false").lower() == "true"
FAIL_KAFKA        = os.getenv("FAIL_KAFKA", "false").lower() == "true"
SERVICE_NAME      = "checkout-service"
PORT              = int(os.getenv("PORT", "8003"))

# ── Metrics ──────────────────────────────────────────────────────
REQUEST_COUNT     = Counter("http_requests_total", "Total requests", ["service", "method", "endpoint", "status"])
REQUEST_DURATION  = Histogram("http_request_duration_seconds", "Latency", ["service", "method", "endpoint"])
ORDERS_TOTAL      = Counter("checkout_orders_total", "Orders created", ["service", "status"])
KAFKA_PUBLISH     = Counter("kafka_messages_published_total", "Kafka publishes", ["service", "topic", "status"])

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(name)s] %(levelname)s %(message)s")
logger = logging.getLogger(SERVICE_NAME)

# ── Models ───────────────────────────────────────────────────────
class CheckoutRequest(BaseModel):
    session_id: str
    payment_method: str = "credit_card"

def row_to_dict(row):
    d = dict(row)
    for k, v in d.items():
        if isinstance(v, Decimal):   d[k] = float(v)
        elif isinstance(v, (uuid.UUID,)): d[k] = str(v)
        elif isinstance(v, datetime): d[k] = v.isoformat()
    return d

# ── Lifecycle ────────────────────────────────────────────────────
db_pool: asyncpg.Pool | None = None
http_client: httpx.AsyncClient | None = None
kafka_producer = None

@asynccontextmanager
async def lifespan(app: FastAPI):
    global db_pool, http_client, kafka_producer
    http_client = httpx.AsyncClient(timeout=10.0)

    # Connect DB
    if not FAIL_DB:
        for attempt in range(10):
            try:
                db_pool = await asyncpg.create_pool(DB_DSN, min_size=2, max_size=10)
                logger.info("✅ Connected to PostgreSQL")
                break
            except Exception as e:
                logger.warning(f"DB attempt {attempt+1}/10: {e}")
                await asyncio.sleep(3)

    # Connect Kafka
    if not FAIL_KAFKA:
        try:
            from aiokafka import AIOKafkaProducer
            kafka_producer = AIOKafkaProducer(
                bootstrap_servers=KAFKA_BROKER,
                value_serializer=lambda v: json.dumps(v).encode()
            )
            await kafka_producer.start()
            logger.info("✅ Connected to Kafka/Redpanda")
        except Exception as e:
            logger.warning(f"Kafka not available: {e}")
            kafka_producer = None

    yield

    if kafka_producer:
        await kafka_producer.stop()
    if http_client:
        await http_client.aclose()
    if db_pool:
        await db_pool.close()

app = FastAPI(title="Checkout Service", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

# ── Chaos Middleware ─────────────────────────────────────────────
@app.middleware("http")
async def chaos_middleware(request, call_next):
    if LATENCY_MS > 0:
        await asyncio.sleep(LATENCY_MS / 1000.0)
    if ERROR_RATE > 0 and random.random() < ERROR_RATE:
        REQUEST_COUNT.labels(SERVICE_NAME, request.method, request.url.path, "500").inc()
        return Response(status_code=500, content='{"error":"chaos injected"}', media_type="application/json")
    resp = await call_next(request)
    REQUEST_COUNT.labels(SERVICE_NAME, request.method, request.url.path, str(resp.status_code)).inc()
    return resp

# ── Health ───────────────────────────────────────────────────────
@app.get("/health")
async def health():
    return {"status": "ok", "service": SERVICE_NAME}

@app.get("/ready")
async def ready():
    checks = {}
    if FAIL_DB or not db_pool:
        raise HTTPException(503, "Database not available")
    async with db_pool.acquire() as conn:
        await conn.fetchval("SELECT 1")
    checks["db"] = True
    checks["kafka"] = kafka_producer is not None
    return {"status": "ready", **checks}

@app.get("/metrics")
async def metrics():
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)

# ── Kafka Helper ─────────────────────────────────────────────────
async def publish_event(topic: str, event: dict):
    if kafka_producer:
        try:
            await kafka_producer.send_and_wait(topic, event)
            KAFKA_PUBLISH.labels(SERVICE_NAME, topic, "success").inc()
        except Exception as e:
            logger.error(f"Kafka publish failed: {e}")
            KAFKA_PUBLISH.labels(SERVICE_NAME, topic, "error").inc()
    else:
        KAFKA_PUBLISH.labels(SERVICE_NAME, topic, "skipped").inc()

# ── Endpoints ────────────────────────────────────────────────────
@app.post("/checkout")
async def checkout(req: CheckoutRequest):
    if FAIL_DB or not db_pool:
        raise HTTPException(503, "Database unavailable")

    with REQUEST_DURATION.labels(SERVICE_NAME, "POST", "/checkout").time():
        # 1. Get cart from cart-service
        try:
            cart_resp = await http_client.get(f"{CART_SERVICE_URL}/cart/{req.session_id}")
            if cart_resp.status_code != 200:
                raise HTTPException(400, "Cart is empty or unavailable")
            cart = cart_resp.json()
        except httpx.RequestError as e:
            raise HTTPException(502, f"Cart service unreachable: {e}")

        if not cart["items"]:
            raise HTTPException(400, "Cart is empty")

        # 2. Create order in DB
        order_id = str(uuid.uuid4())
        async with db_pool.acquire() as conn:
            await conn.execute(
                "INSERT INTO orders (id, session_id, status, total, items) VALUES ($1, $2, $3, $4, $5)",
                uuid.UUID(order_id), req.session_id, "pending", cart["total"],
                json.dumps(cart["items"])
            )

        # 3. Publish order.created event
        await publish_event("order.created", {
            "order_id": order_id, "session_id": req.session_id,
            "total": cart["total"], "items": cart["items"],
            "payment_method": req.payment_method, "timestamp": datetime.utcnow().isoformat()
        })

        # 4. Call payment service
        payment_status = "payment_failed"
        try:
            pay_resp = await http_client.post(f"{PAYMENT_SVC_URL}/pay", json={
                "order_id": order_id, "amount": cart["total"], "method": req.payment_method
            })
            if pay_resp.status_code == 200:
                payment_status = "paid"
        except httpx.RequestError as e:
            logger.error(f"Payment service error: {e}")

        # 5. Update order status
        async with db_pool.acquire() as conn:
            await conn.execute("UPDATE orders SET status=$1, updated_at=NOW() WHERE id=$2",
                               payment_status, uuid.UUID(order_id))

        ORDERS_TOTAL.labels(SERVICE_NAME, payment_status).inc()

        # 6. Publish result event
        await publish_event("order.completed", {
            "order_id": order_id, "status": payment_status, "timestamp": datetime.utcnow().isoformat()
        })

        # 7. Clear cart
        try:
            await http_client.delete(f"{CART_SERVICE_URL}/cart/{req.session_id}")
        except Exception:
            pass

    return {"order_id": order_id, "status": payment_status, "total": cart["total"]}

@app.get("/orders/{order_id}")
async def get_order(order_id: str):
    if FAIL_DB or not db_pool:
        raise HTTPException(503, "Database unavailable")
    with REQUEST_DURATION.labels(SERVICE_NAME, "GET", "/orders/{id}").time():
        async with db_pool.acquire() as conn:
            row = await conn.fetchrow("SELECT * FROM orders WHERE id = $1", uuid.UUID(order_id))
    if not row:
        raise HTTPException(404, "Order not found")
    return row_to_dict(row)

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=PORT)
