#!/usr/bin/env bash
# Stop all sentinelos plugin processes and infrastructure port-forwards
set -uo pipefail

PID_DIR="${TMPDIR:-/tmp}"

GREEN='\033[0;32m'; NC='\033[0m'
ok() { echo -e "${GREEN}✅ $*${NC}"; }

echo "Stopping SentinelOS plugins and infrastructure port-forwards..."

# Kill plugins by PID file
for name in k8s prom pg redis kafka; do
    pidfile="$PID_DIR/sentinel-$name.pid"
    if [ -f "$pidfile" ]; then
        pid=$(cat "$pidfile")
        kill "$pid" 2>/dev/null && ok "Stopped plugin process $pid ($name)" || true
        rm -f "$pidfile"
    fi
done

# Kill infrastructure port-forwards by PID file
for name in pf-pg pf-redis pf-rpanda-admin pf-rpanda-kafka pf-prom; do
    pidfile="$PID_DIR/sentinel-$name.pid"
    if [ -f "$pidfile" ]; then
        pid=$(cat "$pidfile")
        kill "$pid" 2>/dev/null && ok "Stopped port-forward $pid ($name)" || true
        rm -f "$pidfile"
    fi
done

# Belt-and-suspenders: kill any remaining plugin processes on plugin ports
for port in 50053 50054 50055 50056 50057; do
    pid=$(lsof -ti TCP:"$port" -sTCP:LISTEN 2>/dev/null || true)
    if [ -n "$pid" ]; then
        kill "$pid" 2>/dev/null && ok "Killed process on :$port" || true
    fi
done

echo "Done."
