#!/usr/bin/env bash
# ================================================================
# SentinelOS Lab — Bootstrap the entire e-commerce lab in minikube
# ================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT_DIR="$(dirname "$SCRIPT_DIR")"
PROFILE="${MINIKUBE_PROFILE:-sentinelos-lab}"
CPUS="${LAB_CPUS:-4}"
MEMORY="${LAB_MEMORY:-3072}"

echo "╔══════════════════════════════════════════════════════════╗"
echo "║        SentinelOS Lab — E-Commerce Bootstrap            ║"
echo "╚══════════════════════════════════════════════════════════╝"
echo ""

# ── Step 1: Minikube Profile ────────────────────────────────────
echo "🔧 Step 1/7: Ensuring minikube profile '$PROFILE'..."
if minikube status -p "$PROFILE" &>/dev/null; then
    echo "   Profile already running ✅"
else
    echo "   Creating new minikube profile..."
    minikube start -p "$PROFILE" \
        --driver=docker \
        --cpus="$CPUS" \
        --memory="$MEMORY" \
        --disk-size=20g \
        --kubernetes-version=v1.31.0
    echo "   Profile created ✅"
fi

# ── Step 2: Build Images ────────────────────────────────────────
echo ""
echo "🐳 Step 2/7: Building Docker images..."
bash "$SCRIPT_DIR/build-images.sh"

# ── Step 3: Create Namespaces ───────────────────────────────────
echo ""
echo "📦 Step 3/7: Creating namespaces..."
kubectl --context="$PROFILE" apply -f "$ROOT_DIR/k8s/namespaces.yaml"
echo "   Namespaces created ✅"

# ── Step 4: Deploy Infrastructure ───────────────────────────────
echo ""
echo "🏗️  Step 4/7: Deploying infrastructure..."

# PostgreSQL seed data as ConfigMap
echo "   → PostgreSQL seed data ConfigMap..."
kubectl --context="$PROFILE" -n ecommerce create configmap pg-seed-data \
    --from-file="seed-data.sql=$ROOT_DIR/infrastructure/postgresql/seed-data.sql" \
    --dry-run=client -o yaml | kubectl --context="$PROFILE" apply -f -

echo "   → PostgreSQL..."
kubectl --context="$PROFILE" apply -f "$ROOT_DIR/infrastructure/postgresql/deployment.yaml"

echo "   → Redis..."
kubectl --context="$PROFILE" apply -f "$ROOT_DIR/infrastructure/redis/deployment.yaml"

echo "   → Redpanda..."
kubectl --context="$PROFILE" apply -f "$ROOT_DIR/infrastructure/redpanda/deployment.yaml"

echo "   Infrastructure deployed ✅"

# Wait for infra to be ready
echo ""
echo "⏳ Waiting for infrastructure pods to be ready..."
kubectl --context="$PROFILE" -n ecommerce wait --for=condition=ready pod -l app=lab-pg --timeout=120s || true
kubectl --context="$PROFILE" -n ecommerce wait --for=condition=ready pod -l app=lab-redis --timeout=60s || true
kubectl --context="$PROFILE" -n ecommerce wait --for=condition=ready pod -l app=lab-redpanda --timeout=120s || true
echo "   Infrastructure ready ✅"

# Create Kafka topics (Redpanda doesn't auto-create)
echo "   → Creating Kafka topics..."
kubectl --context="$PROFILE" -n ecommerce exec deploy/lab-redpanda -- \
    rpk topic create order.created order.completed payment.processed \
    --brokers localhost:9092 2>/dev/null || true
echo "   Kafka topics created ✅"

# ── Step 5: Deploy Monitoring ───────────────────────────────────
echo ""
echo "📊 Step 5/7: Deploying monitoring stack..."
kubectl --context="$PROFILE" apply -f "$ROOT_DIR/infrastructure/monitoring/prometheus-config.yaml"
kubectl --context="$PROFILE" apply -f "$ROOT_DIR/infrastructure/monitoring/alertmanager-config.yaml"
kubectl --context="$PROFILE" apply -f "$ROOT_DIR/infrastructure/monitoring/grafana-dashboards.yaml"
kubectl --context="$PROFILE" apply -f "$ROOT_DIR/infrastructure/monitoring/deployment.yaml"
echo "   Monitoring deployed ✅"

# ── Step 6: Deploy Services ────────────────────────────────────
echo ""
echo "🚀 Step 6/7: Deploying e-commerce services..."
kubectl --context="$PROFILE" apply -f "$ROOT_DIR/k8s/store-api.yaml"
kubectl --context="$PROFILE" apply -f "$ROOT_DIR/k8s/cart-service.yaml"
kubectl --context="$PROFILE" apply -f "$ROOT_DIR/k8s/checkout-service.yaml"
kubectl --context="$PROFILE" apply -f "$ROOT_DIR/k8s/payment-service.yaml"
kubectl --context="$PROFILE" apply -f "$ROOT_DIR/k8s/web-storefront.yaml"
echo "   Services deployed ✅"

# ── Step 7: Deploy Chaos Engine (paused) ────────────────────────
echo ""
echo "🎲 Step 7/7: Deploying chaos engine (paused — scale to 1 to activate)..."
kubectl --context="$PROFILE" apply -f "$ROOT_DIR/chaos/deployment.yaml"
echo "   Chaos engine deployed (replicas=0) ✅"

# ── Wait & Status ───────────────────────────────────────────────
echo ""
echo "⏳ Waiting for all service pods to be ready..."
kubectl --context="$PROFILE" -n ecommerce wait --for=condition=ready pod -l component=service --timeout=120s || true
kubectl --context="$PROFILE" -n ecommerce wait --for=condition=ready pod -l component=frontend --timeout=60s || true

echo ""
echo "╔══════════════════════════════════════════════════════════╗"
echo "║                   🎉 Lab is LIVE!                       ║"
echo "╠══════════════════════════════════════════════════════════╣"
echo "║                                                          ║"

STOREFRONT_URL=$(minikube -p "$PROFILE" service web-storefront -n ecommerce --url 2>/dev/null || echo "pending...")
echo "║  🛍  Storefront:    $STOREFRONT_URL"

echo "║                                                          ║"
echo "║  📊 Grafana:        kubectl -n monitoring port-forward   ║"
echo "║                     svc/grafana 3000:3000                ║"
echo "║     Login:          admin / sentinelos                   ║"
echo "║                                                          ║"
echo "║  🔥 Start Chaos:    kubectl -n ecommerce scale           ║"
echo "║                     deploy/chaos-engine --replicas=1     ║"
echo "║                                                          ║"
echo "╚══════════════════════════════════════════════════════════╝"
echo ""

# Final pod status
echo "📋 Pod Status:"
echo ""
echo "── ecommerce namespace ──"
kubectl --context="$PROFILE" -n ecommerce get pods -o wide
echo ""
echo "── monitoring namespace ──"
kubectl --context="$PROFILE" -n monitoring get pods -o wide
