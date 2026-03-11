#!/usr/bin/env python3
"""End-to-end test for the e-commerce lab services."""
import urllib.request
import json
import sys

BASE = {
    "store": "http://store-api:8001",
    "cart": "http://cart-service:8002",
    "checkout": "http://checkout-service:8003",
    "payment": "http://payment-service:8004",
}

SESSION = "e2e-test-session"
PASS = 0
FAIL = 0

def test(name, url, method="GET", data=None):
    global PASS, FAIL
    try:
        req = urllib.request.Request(url, method=method)
        if data:
            req.data = json.dumps(data).encode()
            req.add_header("Content-Type", "application/json")
        resp = urllib.request.urlopen(req, timeout=10)
        body = json.loads(resp.read())
        print(f"  ✅ {name}: {json.dumps(body)[:120]}")
        PASS += 1
        return body
    except Exception as e:
        print(f"  ❌ {name}: {e}")
        FAIL += 1
        return None

print("═══ Health Checks ═══")
test("Store API", f"{BASE['store']}/health")
test("Cart Service", f"{BASE['cart']}/health")
test("Checkout Service", f"{BASE['checkout']}/health")
test("Payment Service", f"{BASE['payment']}/health")

print("\n═══ Readiness ═══")
test("Store ready", f"{BASE['store']}/ready")
test("Cart ready", f"{BASE['cart']}/ready")
test("Checkout ready", f"{BASE['checkout']}/ready")
test("Payment ready", f"{BASE['payment']}/ready")

print("\n═══ Products ═══")
products = test("List products", f"{BASE['store']}/products?limit=5")
if products:
    print(f"       → Got {len(products)} products")

test("Search", f"{BASE['store']}/search?q=keyboard")
test("Get product 1", f"{BASE['store']}/products/1")

print("\n═══ Cart Flow ═══")
test("Add item 1", f"{BASE['cart']}/cart/{SESSION}/add", "POST", {"product_id": 1, "quantity": 2})
test("Add item 2", f"{BASE['cart']}/cart/{SESSION}/add", "POST", {"product_id": 11, "quantity": 1})
cart = test("Get cart", f"{BASE['cart']}/cart/{SESSION}")
if cart:
    print(f"       → {cart['item_count']} items, total: ${cart['total']}")

print("\n═══ Checkout + Payment ═══")
order = test("Checkout", f"{BASE['checkout']}/checkout", "POST", {"session_id": SESSION, "payment_method": "credit_card"})
if order:
    print(f"       → Order: {order['order_id'][:8]}... status={order['status']} total=${order['total']}")
    test("Get order", f"{BASE['checkout']}/orders/{order['order_id']}")

print("\n═══ Metrics ═══")
for svc in ["store", "cart", "checkout", "payment"]:
    try:
        resp = urllib.request.urlopen(f"{BASE[svc]}/metrics", timeout=5)
        lines = resp.read().decode().split("\n")
        metric_count = len([l for l in lines if l and not l.startswith("#")])
        print(f"  ✅ {svc}: {metric_count} metrics")
        PASS += 1
    except Exception as e:
        print(f"  ❌ {svc} metrics: {e}")
        FAIL += 1

print(f"\n{'═'*40}")
print(f"Results: {PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL > 0 else 0)
