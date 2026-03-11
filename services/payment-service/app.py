"""Payment Service — Processes payments, publishes results to Kafka."""

import os, json, random, asyncio, logging, uuid
from contextlib import asynccontextmanager
from decimal import Decimal
from datetime import datetime

import asyncpg
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from starlette.responses import Response
from pydantic import BaseModel
from prometheus_client import Counter, Histogram, generate_latest, CONTENT_TYPE_LATEST

# ── Config ───────────────────────────────────────────────────────
DB_DSN          = os.getenv("DATABASE_URL", "postgresql://postgres:labpass@lab-pg:5432/ecommerce")
KAFKA_BROKER    = os.getenv("KAFKA_BROKER", "lab-redpanda:9092")
LATENCY_MS      = int(os.getenv("LATENCY_MS", "0"))
ERROR_RATE      = float(os.getenv("ERROR_RATE", "0.0"))
FAIL_DB         = os.getenv("FAIL_DB", "false").lower() == "true"
FAIL_KAFKA      = os.getenv("FAIL_KAFKA", "false").lower() == "true"
PAYMENT_FAILURE = float(os.getenv("PAYMENT_FAILURE_RATE", "0.05"))  # 5% natural failure
SERVICE_NAME    = "payment-service"
PORT            = int(os.getenv("PORT", "8004"))

# ── Metrics ──────────────────────────────────────────────────────
REQUEST_COUNT      = Counter("http_requests_total", "Total requests", ["service", "method", "endpoint", "status"])
REQUEST_DURATION   = Histogram("http_request_duration_seconds", "Latency", ["service", "method", "endpoint"])
PAYMENTS_TOTAL     = Counter("payment_processed_total", "Payments processed", ["service", "status"])
PAYMENT_DURATION   = Histogram("payment_duration_seconds", "Payment processing time", ["service"])
KAFKA_PUBLISH      = Counter("kafka_messages_published_total", "Kafka publishes", ["service", "topic", "status"])

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(name)s] %(levelname)s %(message)s")
logger = logging.getLogger(SERVICE_NAME)

# ── Models ───────────────────────────────────────────────────────
class PayRequest(BaseModel):
    order_id: str
    amount: float
    method: str = "credit_card"

def row_to_dict(row):
    d = dict(row)
    for k, v in d.items():
        if isinstance(v, Decimal):    d[k] = float(v)
        elif isinstance(v, (uuid.UUID,)): d[k] = str(v)
        elif isinstance(v, datetime): d[k] = v.isoformat()
    return d

# ── Lifecycle ────────────────────────────────────────────────────
db_pool: asyncpg.Pool | None = None
kafka_producer = None

@asynccontextmanager
async def lifespan(app: FastAPI):
    global db_pool, kafka_producer

    if not FAIL_DB:
        for attempt in range(10):
            try:
                db_pool = await asyncpg.create_pool(DB_DSN, min_size=2, max_size=10)
                logger.info("✅ Connected to PostgreSQL")
                break
            except Exception as e:
                logger.warning(f"DB attempt {attempt+1}/10: {e}")
                await asyncio.sleep(3)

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

    yield

    if kafka_producer:
        await kafka_producer.stop()
    if db_pool:
        await db_pool.close()

app = FastAPI(title="Payment Service", lifespan=lifespan)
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
    if FAIL_DB or not db_pool:
        raise HTTPException(503, "Database not available")
    async with db_pool.acquire() as conn:
        await conn.fetchval("SELECT 1")
    return {"status": "ready", "db": True, "kafka": kafka_producer is not None}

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

# ── Payment Endpoint ─────────────────────────────────────────────
@app.post("/pay")
async def process_payment(req: PayRequest):
    if FAIL_DB or not db_pool:
        raise HTTPException(503, "Database unavailable")

    with PAYMENT_DURATION.labels(SERVICE_NAME).time():
        with REQUEST_DURATION.labels(SERVICE_NAME, "POST", "/pay").time():
            # Simulate payment processing delay (50-200ms)
            await asyncio.sleep(random.uniform(0.05, 0.2))

            # Simulate natural payment failures (card declined, etc.)
            success = random.random() > PAYMENT_FAILURE
            status = "completed" if success else "declined"

            payment_id = str(uuid.uuid4())
            async with db_pool.acquire() as conn:
                await conn.execute(
                    "INSERT INTO payments (id, order_id, amount, status, method) VALUES ($1, $2, $3, $4, $5)",
                    uuid.UUID(payment_id), uuid.UUID(req.order_id), req.amount, status, req.method
                )

            PAYMENTS_TOTAL.labels(SERVICE_NAME, status).inc()

            # Publish event
            await publish_event("payment.processed", {
                "payment_id": payment_id, "order_id": req.order_id,
                "amount": req.amount, "status": status,
                "timestamp": datetime.utcnow().isoformat()
            })

            if not success:
                raise HTTPException(402, detail={"error": "Payment declined", "payment_id": payment_id})

    return {"payment_id": payment_id, "order_id": req.order_id, "status": status, "amount": req.amount}

@app.get("/payments/{payment_id}")
async def get_payment(payment_id: str):
    if FAIL_DB or not db_pool:
        raise HTTPException(503, "Database unavailable")
    async with db_pool.acquire() as conn:
        row = await conn.fetchrow("SELECT * FROM payments WHERE id = $1", uuid.UUID(payment_id))
    if not row:
        raise HTTPException(404, "Payment not found")
    return row_to_dict(row)

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=PORT)
