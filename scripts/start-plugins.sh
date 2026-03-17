#!/usr/bin/env bash
# ================================================================
# SentinelOS Lab — Wire production plugins to the e-commerce lab
#
# What this does:
#   1. Port-forward all in-cluster infra services to localhost
#      (PostgreSQL :5432, Redis :6379, Redpanda admin :9644/:9092)
#      Prometheus port-forward assumed already running on :9090
#      (via `make port-forward` or `make prometheus`)
#   2. Build plugins if binaries are missing
#   3. Start all 5 production Go plugins as background processes
#
# Usage:
#   bash scripts/start-plugins.sh
#   PLUGINS_DIR=/path/to/sentinelos-plugins bash scripts/start-plugins.sh
#
# Stop with:
#   bash scripts/stop-plugins.sh   OR   make wire-plugins-stop
# ================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT_DIR="$(dirname "$SCRIPT_DIR")"
PROFILE="${MINIKUBE_PROFILE:-sentinelos-lab}"
PLUGINS_DIR="${PLUGINS_DIR:-$(dirname "$ROOT_DIR")/sentinelos-plugins}"
PID_DIR="${TMPDIR:-/tmp}"

# Colours
GREEN='\033[0;32m'; YELLOW='\033[1;33m'; RED='\033[0;31m'; NC='\033[0m'
ok()   { echo -e "${GREEN}✅ $*${NC}"; }
warn() { echo -e "${YELLOW}⚠️  $*${NC}"; }
fail() { echo -e "${RED}❌ $*${NC}"; }

echo "╔══════════════════════════════════════════════════════════╗"
echo "║        SentinelOS Lab — Plugin Wiring                   ║"
echo "╚══════════════════════════════════════════════════════════╝"
echo ""

# ── Validate plugins repo ────────────────────────────────────────
if [ ! -d "$PLUGINS_DIR" ]; then
    fail "sentinelos-plugins not found at $PLUGINS_DIR"
    echo "   Set PLUGINS_DIR=/path/to/sentinelos-plugins and retry."
    exit 1
fi

# ── Validate minikube ────────────────────────────────────────────
if ! minikube status -p "$PROFILE" &>/dev/null; then
    fail "minikube profile '$PROFILE' is not running. Run 'make up' first."
    exit 1
fi
ok "Minikube profile '$PROFILE' is running"

# ── Build plugins if needed ──────────────────────────────────────
echo ""
echo "🔨 Checking plugin binaries..."
if [ ! -f "$PLUGINS_DIR/bin/kubernetes-plugin" ] || [ ! -f "$PLUGINS_DIR/bin/prometheus-plugin" ]; then
    echo "   Binaries missing — building all plugins..."
    (cd "$PLUGINS_DIR" && make build)
    ok "Plugins built"
else
    ok "Plugin binaries already present"
fi

# ── Helper: start a port-forward ────────────────────────────────
start_pf() {
    local label="$1" namespace="$2" svc="$3" ports="$4" pidfile="$5"
    if lsof -iTCP:"${ports%%:*}" -sTCP:LISTEN &>/dev/null 2>&1; then
        ok "$label already forwarded on :${ports%%:*}"
        return
    fi
    kubectl --context="$PROFILE" -n "$namespace" port-forward "svc/$svc" "$ports" \
        &>/dev/null &
    echo $! > "$pidfile"
    sleep 1
    if lsof -iTCP:"${ports%%:*}" -sTCP:LISTEN &>/dev/null 2>&1; then
        ok "$label → localhost:${ports%%:*}"
    else
        warn "$label port-forward may have failed (check svc/$svc in $namespace)"
    fi
}

# ── Port-forwards for plugin dependencies ───────────────────────
echo ""
echo "🔗 Starting infrastructure port-forwards..."

start_pf "PostgreSQL    " ecommerce lab-pg       5432:5432 "$PID_DIR/sentinel-pf-pg.pid"
start_pf "Redis         " ecommerce lab-redis    6379:6379 "$PID_DIR/sentinel-pf-redis.pid"
start_pf "Redpanda admin" ecommerce lab-redpanda 9644:9644 "$PID_DIR/sentinel-pf-rpanda-admin.pid"
start_pf "Redpanda kafka" ecommerce lab-redpanda 9092:9092 "$PID_DIR/sentinel-pf-rpanda-kafka.pid"

# Prometheus — forward if not already up
start_pf "Prometheus    " monitoring prometheus  9090:9090 "$PID_DIR/sentinel-pf-prom.pid"

# ── Helper: start a plugin ───────────────────────────────────────
start_plugin() {
    local name="$1" port="$2" pidfile="$3" logfile="$4"
    shift 4  # remaining args are env var assignments

    if lsof -iTCP:"$port" -sTCP:LISTEN &>/dev/null 2>&1; then
        ok "$name already running on :$port"
        return
    fi

    local bin="$PLUGINS_DIR/bin/$name"
    if [ ! -f "$bin" ]; then
        fail "$bin not found — skipping"
        return
    fi

    # Build env prefix from remaining args
    local env_prefix=""
    for kv in "$@"; do
        env_prefix="$env_prefix $kv"
    done

    eval "PORT=$port $env_prefix $bin > $logfile 2>&1 &"
    echo $! > "$pidfile"
    sleep 1

    if lsof -iTCP:"$port" -sTCP:LISTEN &>/dev/null 2>&1; then
        ok "$name → :$port   (log: $logfile)"
    else
        warn "$name may have failed to start on :$port — check $logfile"
    fi
}

# ── Start production plugins ─────────────────────────────────────
echo ""
echo "🚀 Starting production plugins..."

PG_DSN="${PG_DSN:-postgres://postgres:postgres@localhost:5432/postgres?sslmode=disable}"

start_plugin "kubernetes-plugin" 50053 \
    "$PID_DIR/sentinel-k8s.pid" "/tmp/sentinel-k8s.log" \
    "KUBE_CONTEXT=$PROFILE" \
    "KUBE_NAMESPACE=ecommerce"

start_plugin "prometheus-plugin" 50054 \
    "$PID_DIR/sentinel-prom.pid" "/tmp/sentinel-prom.log" \
    "PROMETHEUS_URL=http://localhost:9090"

start_plugin "postgresql-plugin" 50055 \
    "$PID_DIR/sentinel-pg.pid" "/tmp/sentinel-pg.log" \
    "PG_DSN=$PG_DSN"

start_plugin "redis-plugin" 50056 \
    "$PID_DIR/sentinel-redis.pid" "/tmp/sentinel-redis.log" \
    "REDIS_URL=redis://localhost:6379"

start_plugin "kafka-plugin" 50057 \
    "$PID_DIR/sentinel-kafka.pid" "/tmp/sentinel-kafka.log" \
    "KAFKA_ADMIN_URL=http://localhost:9644" \
    "KAFKA_BROKERS=localhost:9092"

# ── Summary ──────────────────────────────────────────────────────
echo ""
echo "╔══════════════════════════════════════════════════════════╗"
echo "║              Plugin Wiring Complete                     ║"
echo "╠══════════════════════════════════════════════════════════╣"
echo "║                                                          ║"
echo "║  gRPC Plugin Ports:                                      ║"
echo "║    kubernetes-plugin  →  localhost:50053                 ║"
echo "║    prometheus-plugin  →  localhost:50054                 ║"
echo "║    postgresql-plugin  →  localhost:50055                 ║"
echo "║    redis-plugin       →  localhost:50056                 ║"
echo "║    kafka-plugin       →  localhost:50057                 ║"
echo "║                                                          ║"
echo "║  Logs: /tmp/sentinel-{k8s,prom,pg,redis,kafka}.log      ║"
echo "║                                                          ║"
echo "║  Enable in SentinelOS:                                   ║"
echo "║    Edit config/plugins.toml → set enabled = true        ║"
echo "║    Restart SentinelOS API                                ║"
echo "║                                                          ║"
echo "║  Stop: make wire-plugins-stop                            ║"
echo "╚══════════════════════════════════════════════════════════╝"
