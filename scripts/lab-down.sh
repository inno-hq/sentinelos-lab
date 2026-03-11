#!/usr/bin/env bash
# ================================================================
# SentinelOS Lab — Teardown
# ================================================================
set -euo pipefail

PROFILE="${MINIKUBE_PROFILE:-sentinelos-lab}"

echo "🛑 Tearing down SentinelOS Lab..."
echo ""

read -p "This will delete the entire '$PROFILE' minikube profile. Continue? [y/N] " -n 1 -r
echo ""
if [[ ! $REPLY =~ ^[Yy]$ ]]; then
    echo "Aborted."
    exit 0
fi

echo "Deleting minikube profile '$PROFILE'..."
minikube delete -p "$PROFILE"

echo ""
echo "✅ Lab teardown complete."
