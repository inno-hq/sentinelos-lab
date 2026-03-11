"""Cart Service — Shopping cart backed by Redis."""

import os, json, random, asyncio, logging
from contextlib import asynccontextmanager

import redis.asyncio as aioredis
import httpx
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from starlette.responses import Response
from pydantic import BaseModel
from prometheus_client import Counter, Histogram, Gauge, generate_latest, CONTENT_TYPE_LATEST

# ── Config ───────────────────────────────────────────────────────
REDIS_URL      = os.getenv("REDIS_URL", "redis://lab-redis:6379/0")
STORE_API_URL  = os.getenv("STORE_API_URL", "http://store-api:8001")
LATENCY_MS     = int(os.getenv("LATENCY_MS", "0"))
ERROR_RATE     = float(os.getenv("ERROR_RATE", "0.0"))
FAIL_REDIS     = os.getenv("FAIL_REDIS", "false").lower() == "true"
SERVICE_NAME   = "cart-service"
PORT           = int(os.getenv("PORT", "8002"))

# ── Metrics ──────────────────────────────────────────────────────
REQUEST_COUNT    = Counter("http_requests_total", "Total requests", ["service", "method", "endpoint", "status"])
REQUEST_DURATION = Histogram("http_request_duration_seconds", "Latency", ["service", "method", "endpoint"])
REDIS_DURATION   = Histogram("redis_operation_duration_seconds", "Redis op latency", ["service", "operation"])
CART_SESSIONS    = Gauge("cart_active_sessions", "Active cart sessions", ["service"])

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(name)s] %(levelname)s %(message)s")
logger = logging.getLogger(SERVICE_NAME)

# ── Models ───────────────────────────────────────────────────────
class AddItemRequest(BaseModel):
    product_id: int
    quantity: int = 1

# ── Lifecycle ────────────────────────────────────────────────────
redis_client: aioredis.Redis | None = None
http_client: httpx.AsyncClient | None = None

@asynccontextmanager
async def lifespan(app: FastAPI):
    global redis_client, http_client
    http_client = httpx.AsyncClient(timeout=10.0)
    if not FAIL_REDIS:
        for attempt in range(10):
            try:
                redis_client = aioredis.from_url(REDIS_URL, decode_responses=True)
                await redis_client.ping()
                logger.info("✅ Connected to Redis")
                break
            except Exception as e:
                logger.warning(f"Redis connect attempt {attempt+1}/10: {e}")
                await asyncio.sleep(3)
    yield
    if redis_client:
        await redis_client.close()
    if http_client:
        await http_client.aclose()

app = FastAPI(title="Cart Service", lifespan=lifespan)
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
    if FAIL_REDIS or not redis_client:
        raise HTTPException(503, "Redis not available")
    await redis_client.ping()
    return {"status": "ready", "redis": True}

@app.get("/metrics")
async def metrics():
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)

# ── Cart Endpoints ───────────────────────────────────────────────
def _cart_key(session_id: str) -> str:
    return f"cart:{session_id}"

@app.get("/cart/{session_id}")
async def get_cart(session_id: str):
    if FAIL_REDIS or not redis_client:
        raise HTTPException(503, "Redis unavailable")
    with REQUEST_DURATION.labels(SERVICE_NAME, "GET", "/cart").time():
        with REDIS_DURATION.labels(SERVICE_NAME, "hgetall").time():
            raw = await redis_client.hgetall(_cart_key(session_id))
    items = []
    total = 0.0
    for product_id_str, data_str in raw.items():
        item = json.loads(data_str)
        items.append(item)
        total += item["price"] * item["quantity"]
    return {"session_id": session_id, "items": items, "total": round(total, 2), "item_count": len(items)}

@app.post("/cart/{session_id}/add")
async def add_to_cart(session_id: str, req: AddItemRequest):
    if FAIL_REDIS or not redis_client:
        raise HTTPException(503, "Redis unavailable")
    with REQUEST_DURATION.labels(SERVICE_NAME, "POST", "/cart/add").time():
        # Validate product exists and get price from store-api
        try:
            resp = await http_client.get(f"{STORE_API_URL}/products/{req.product_id}")
            if resp.status_code != 200:
                raise HTTPException(404, f"Product {req.product_id} not found")
            product = resp.json()
        except httpx.RequestError as e:
            raise HTTPException(502, f"Store API unreachable: {e}")

        # Check existing quantity in cart
        existing = await redis_client.hget(_cart_key(session_id), str(req.product_id))
        quantity = req.quantity
        if existing:
            quantity += json.loads(existing)["quantity"]

        item_data = {
            "product_id": req.product_id,
            "name": product["name"],
            "price": product["price"],
            "quantity": quantity,
        }
        with REDIS_DURATION.labels(SERVICE_NAME, "hset").time():
            await redis_client.hset(_cart_key(session_id), str(req.product_id), json.dumps(item_data))
            await redis_client.expire(_cart_key(session_id), 3600)  # 1 hour TTL
    return {"status": "added", "item": item_data}

@app.delete("/cart/{session_id}/remove/{product_id}")
async def remove_from_cart(session_id: str, product_id: int):
    if FAIL_REDIS or not redis_client:
        raise HTTPException(503, "Redis unavailable")
    with REQUEST_DURATION.labels(SERVICE_NAME, "DELETE", "/cart/remove").time():
        with REDIS_DURATION.labels(SERVICE_NAME, "hdel").time():
            removed = await redis_client.hdel(_cart_key(session_id), str(product_id))
    if not removed:
        raise HTTPException(404, "Item not in cart")
    return {"status": "removed", "product_id": product_id}

@app.delete("/cart/{session_id}")
async def clear_cart(session_id: str):
    if FAIL_REDIS or not redis_client:
        raise HTTPException(503, "Redis unavailable")
    await redis_client.delete(_cart_key(session_id))
    return {"status": "cleared", "session_id": session_id}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=PORT)
