"""Store/Catalog API — Product browsing and search."""

import os, random, asyncio, logging
from contextlib import asynccontextmanager
from decimal import Decimal
from datetime import datetime

import asyncpg
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from starlette.responses import Response
from prometheus_client import Counter, Histogram, Gauge, generate_latest, CONTENT_TYPE_LATEST

# ── Config ───────────────────────────────────────────────────────
DB_DSN       = os.getenv("DATABASE_URL", "postgresql://postgres:labpass@lab-pg:5432/ecommerce")
LATENCY_MS   = int(os.getenv("LATENCY_MS", "0"))
ERROR_RATE   = float(os.getenv("ERROR_RATE", "0.0"))
FAIL_DB      = os.getenv("FAIL_DB", "false").lower() == "true"
SERVICE_NAME = "store-api"
PORT         = int(os.getenv("PORT", "8001"))

# ── Metrics ──────────────────────────────────────────────────────
REQUEST_COUNT    = Counter("http_requests_total", "Total requests", ["service", "method", "endpoint", "status"])
REQUEST_DURATION = Histogram("http_request_duration_seconds", "Latency", ["service", "method", "endpoint"])
DB_DURATION      = Histogram("db_query_duration_seconds", "DB latency", ["service", "query"])
DB_CONNECTIONS   = Gauge("db_active_connections", "Active DB pool connections", ["service"])

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(name)s] %(levelname)s %(message)s")
logger = logging.getLogger(SERVICE_NAME)

# ── Helpers ──────────────────────────────────────────────────────
def row_to_dict(row):
    d = dict(row)
    for k, v in d.items():
        if isinstance(v, Decimal):   d[k] = float(v)
        elif isinstance(v, datetime): d[k] = v.isoformat()
    return d

# ── Lifecycle ────────────────────────────────────────────────────
db_pool: asyncpg.Pool | None = None

@asynccontextmanager
async def lifespan(app: FastAPI):
    global db_pool
    if not FAIL_DB:
        for attempt in range(10):
            try:
                db_pool = await asyncpg.create_pool(DB_DSN, min_size=2, max_size=10)
                logger.info("✅ Connected to PostgreSQL")
                break
            except Exception as e:
                logger.warning(f"DB connect attempt {attempt+1}/10 failed: {e}")
                await asyncio.sleep(3)
    yield
    if db_pool:
        await db_pool.close()

app = FastAPI(title="Store API", lifespan=lifespan)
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
    return {"status": "ready", "db": True}

@app.get("/metrics")
async def metrics():
    if db_pool:
        DB_CONNECTIONS.labels(SERVICE_NAME).set(db_pool.get_size())
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)

# ── Endpoints ────────────────────────────────────────────────────
@app.get("/products")
async def list_products(limit: int = 50, offset: int = 0):
    if FAIL_DB or not db_pool:
        raise HTTPException(503, "Database unavailable")
    with REQUEST_DURATION.labels(SERVICE_NAME, "GET", "/products").time():
        with DB_DURATION.labels(SERVICE_NAME, "list_products").time():
            async with db_pool.acquire() as conn:
                rows = await conn.fetch(
                    "SELECT id, name, description, price, category, image_url, stock "
                    "FROM products ORDER BY id LIMIT $1 OFFSET $2", limit, offset)
    return [row_to_dict(r) for r in rows]

@app.get("/products/{product_id}")
async def get_product(product_id: int):
    if FAIL_DB or not db_pool:
        raise HTTPException(503, "Database unavailable")
    with REQUEST_DURATION.labels(SERVICE_NAME, "GET", "/products/{id}").time():
        async with db_pool.acquire() as conn:
            row = await conn.fetchrow("SELECT * FROM products WHERE id = $1", product_id)
    if not row:
        raise HTTPException(404, "Product not found")
    return row_to_dict(row)

@app.get("/search")
async def search_products(q: str = Query(..., min_length=1)):
    if FAIL_DB or not db_pool:
        raise HTTPException(503, "Database unavailable")
    with REQUEST_DURATION.labels(SERVICE_NAME, "GET", "/search").time():
        async with db_pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT id, name, description, price, category, image_url, stock "
                "FROM products WHERE name ILIKE $1 OR category ILIKE $1 LIMIT 20",
                f"%{q}%")
    return [row_to_dict(r) for r in rows]

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=PORT)
