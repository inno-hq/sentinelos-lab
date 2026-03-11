#!/usr/bin/env bash
# ================================================================
# SentinelOS Lab — Build all Docker images inside minikube
# ================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT_DIR="$(dirname "$SCRIPT_DIR")"
PROFILE="${MINIKUBE_PROFILE:-sentinelos-lab}"

echo "🔧 Building images inside minikube profile: $PROFILE"
echo "   (Using minikube's Docker daemon)"

# Point Docker CLI at minikube's Docker daemon
eval $(minikube -p "$PROFILE" docker-env)

SERVICES=(store-api cart-service checkout-service payment-service web-storefront)

for svc in "${SERVICES[@]}"; do
    echo ""
    echo "━━━ Building sentinelos-lab/$svc ━━━"
    docker build -t "sentinelos-lab/$svc:latest" "$ROOT_DIR/services/$svc"
    echo "✅ sentinelos-lab/$svc:latest"
done

echo ""
echo "━━━ Building sentinelos-lab/chaos-engine ━━━"
docker build -t "sentinelos-lab/chaos-engine:latest" "$ROOT_DIR/chaos"
echo "✅ sentinelos-lab/chaos-engine:latest"

echo ""
echo "🎉 All 6 images built successfully!"
docker images | grep sentinelos-lab
