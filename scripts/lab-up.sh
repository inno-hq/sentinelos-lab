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
echo "🔧 Step 1/8: Ensuring minikube profile '$PROFILE'..."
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
echo "🐳 Step 2/8: Building Docker images..."
bash "$SCRIPT_DIR/build-images.sh"

# ── Step 3: Create Namespaces ───────────────────────────────────
echo ""
echo "📦 Step 3/8: Creating namespaces..."
kubectl --context="$PROFILE" apply -f "$ROOT_DIR/k8s/namespaces.yaml"
echo "   Namespaces created ✅"

# ── Step 4: Deploy Infrastructure ───────────────────────────────
echo ""
echo "🏗️  Step 4/8: Deploying infrastructure..."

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
echo "📊 Step 5/8: Deploying monitoring stack..."
kubectl --context="$PROFILE" apply -f "$ROOT_DIR/infrastructure/monitoring/prometheus-config.yaml"
kubectl --context="$PROFILE" apply -f "$ROOT_DIR/infrastructure/monitoring/alertmanager-config.yaml"
kubectl --context="$PROFILE" apply -f "$ROOT_DIR/infrastructure/monitoring/grafana-dashboards.yaml"
kubectl --context="$PROFILE" apply -f "$ROOT_DIR/infrastructure/monitoring/deployment.yaml"
echo "   Monitoring deployed ✅"

# ── Step 6: Deploy Services ────────────────────────────────────
echo ""
echo "🚀 Step 6/8: Deploying e-commerce services..."
kubectl --context="$PROFILE" apply -f "$ROOT_DIR/k8s/store-api.yaml"
kubectl --context="$PROFILE" apply -f "$ROOT_DIR/k8s/cart-service.yaml"
kubectl --context="$PROFILE" apply -f "$ROOT_DIR/k8s/checkout-service.yaml"
kubectl --context="$PROFILE" apply -f "$ROOT_DIR/k8s/payment-service.yaml"
kubectl --context="$PROFILE" apply -f "$ROOT_DIR/k8s/web-storefront.yaml"
echo "   Services deployed ✅"

# ── Step 7/8: Deploy Chaos Engine (paused) ────────────────────────
echo ""
echo "🎲 Step 7/8: Deploying chaos engine (paused — scale to 1 to activate)..."
kubectl --context="$PROFILE" apply -f "$ROOT_DIR/chaos/deployment.yaml"
echo "   Chaos engine deployed (replicas=0) ✅"

# ── Step 8/8: Deploy SentinelOS ─────────────────────────────────
echo ""
echo "🧠 Step 8/8: Deploying SentinelOS into lab cluster..."
SENTINELOS_DIR="${SENTINELOS_DIR:-$(dirname "$ROOT_DIR")/sentinelos}"
PLUGINS_DIR="${PLUGINS_DIR:-$(dirname "$ROOT_DIR")/sentinelos-plugins}"
HELM_DIR="$SENTINELOS_DIR/infrastructure/k8s/helm/sentinelos"

if [ -d "$HELM_DIR" ]; then
    # Build SentinelOS images inside minikube
    echo "   → Building SentinelOS images..."
    eval $(minikube docker-env -p "$PROFILE")
    docker build -t sentinelos/core:latest "$SENTINELOS_DIR" -f "$SENTINELOS_DIR/Dockerfile" 2>/dev/null
    docker build -t sentinelos/web:latest "$SENTINELOS_DIR/web" 2>/dev/null
    [ -d "$PLUGINS_DIR" ] && docker build -t sentinelos/plugin-example:latest "$PLUGINS_DIR" -f "$PLUGINS_DIR/Dockerfile" 2>/dev/null || true

    # Ensure bitnami/postgresql is available
    docker pull bitnami/postgresql:latest 2>/dev/null || true

    # Deploy with Helm
    echo "   → Helm install sentinelos..."
    helm upgrade --install sentinelos "$HELM_DIR" \
        --kube-context="$PROFILE" \
        --namespace sentinelos \
        --create-namespace \
        --set postgresql.auth.password=sentinel123 \
        --set postgresql.image.tag=latest \
        --set ingress.enabled=false \
        --set monitoring.enabled=false \
        --wait --timeout=120s 2>/dev/null || true
    echo "   SentinelOS deployed ✅"
else
    echo "   [SKIP] SentinelOS repo not found at $SENTINELOS_DIR"
    echo "   Set SENTINELOS_DIR to enable SentinelOS deployment"
fi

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
echo "║  Starting port-forwards...                               ║"
echo "║                                                          ║"

# Start background port-forwards for Grafana, Prometheus, and SentinelOS
kubectl --context="$PROFILE" -n monitoring port-forward svc/grafana 3001:3000 &>/dev/null &
GRAFANA_PID=$!
kubectl --context="$PROFILE" -n monitoring port-forward svc/prometheus 9090:9090 &>/dev/null &
PROM_PID=$!
kubectl --context="$PROFILE" -n sentinelos port-forward svc/sentinel-core 8000:8000 &>/dev/null 2>&1 &
CORE_PID=$!
kubectl --context="$PROFILE" -n sentinelos port-forward svc/sentinel-web 8080:3000 &>/dev/null 2>&1 &
WEB_PID=$!
sleep 2

echo "║  📊 Grafana:         http://localhost:3001               ║"
echo "║     Login:           admin / sentinelos                  ║"
echo "║  📈 Prometheus:      http://localhost:9090               ║"
echo "║  🧠 SentinelOS API:  http://localhost:8000/health        ║"
echo "║  🖥  SentinelOS Web:  http://localhost:8080               ║"
echo "║                                                          ║"
echo "║  🔥 Start Chaos:    sentinel lab chaos start             ║"
echo "║                                                          ║"
echo "║  To stop port-forwards:  kill $GRAFANA_PID $PROM_PID $CORE_PID $WEB_PID"
echo "║  Or just:  make port-forward-stop                        ║"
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
echo ""
echo "── sentinelos namespace ──"
kubectl --context="$PROFILE" -n sentinelos get pods -o wide 2>/dev/null || echo "  (SentinelOS not deployed)"
