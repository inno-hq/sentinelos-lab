"""
SentinelOS Lab — Chaos Engine
Randomly injects faults into the e-commerce lab to trigger SentinelOS detection.
"""

import os, sys, random, time, subprocess, json, logging, yaml
from datetime import datetime
from pathlib import Path

logging.basicConfig(level=logging.INFO, format="%(asctime)s [chaos-engine] %(levelname)s %(message)s")
logger = logging.getLogger("chaos-engine")

NAMESPACE = os.getenv("NAMESPACE", "ecommerce")
INTENSITY = os.getenv("INTENSITY", "medium")  # low, medium, high
DRY_RUN   = os.getenv("DRY_RUN", "false").lower() == "true"

# ── Fault Catalog ────────────────────────────────────────────────
FAULTS = {
    "latency-inject": {
        "description": "Inject latency into a service",
        "targets": ["store-api", "cart-service", "checkout-service", "payment-service"],
        "apply": lambda t, v: set_env(t, "LATENCY_MS", str(v)),
        "heal":  lambda t: set_env(t, "LATENCY_MS", "0"),
        "values": {"low": 500, "medium": 2000, "high": 5000},
        "weight": {"low": 3, "medium": 5, "high": 4},
    },
    "error-rate": {
        "description": "Inject random HTTP 500 errors",
        "targets": ["store-api", "cart-service", "checkout-service", "payment-service"],
        "apply": lambda t, v: set_env(t, "ERROR_RATE", str(v)),
        "heal":  lambda t: set_env(t, "ERROR_RATE", "0.0"),
        "values": {"low": 0.05, "medium": 0.15, "high": 0.40},
        "weight": {"low": 3, "medium": 5, "high": 4},
    },
    "db-failure": {
        "description": "Simulate database connection failure",
        "targets": ["store-api", "checkout-service", "payment-service"],
        "apply": lambda t, v: set_env(t, "FAIL_DB", "true"),
        "heal":  lambda t: set_env(t, "FAIL_DB", "false"),
        "values": {"low": True, "medium": True, "high": True},
        "weight": {"low": 1, "medium": 2, "high": 3},
    },
    "redis-failure": {
        "description": "Simulate Redis connection failure",
        "targets": ["cart-service"],
        "apply": lambda t, v: set_env(t, "FAIL_REDIS", "true"),
        "heal":  lambda t: set_env(t, "FAIL_REDIS", "false"),
        "values": {"low": True, "medium": True, "high": True},
        "weight": {"low": 1, "medium": 2, "high": 3},
    },
    "kafka-failure": {
        "description": "Simulate Kafka/Redpanda connection failure",
        "targets": ["checkout-service", "payment-service"],
        "apply": lambda t, v: set_env(t, "FAIL_KAFKA", "true"),
        "heal":  lambda t: set_env(t, "FAIL_KAFKA", "false"),
        "values": {"low": True, "medium": True, "high": True},
        "weight": {"low": 1, "medium": 2, "high": 2},
    },
    "pod-kill": {
        "description": "Delete a pod to simulate crash",
        "targets": ["store-api", "cart-service", "checkout-service", "payment-service"],
        "apply": lambda t, v: kill_pod(t),
        "heal":  lambda t: None,  # K8s auto-restarts
        "values": {"low": True, "medium": True, "high": True},
        "weight": {"low": 1, "medium": 2, "high": 3},
    },
    "resource-pressure": {
        "description": "Set tight CPU/memory limits",
        "targets": ["store-api", "cart-service", "checkout-service", "payment-service"],
        "apply": lambda t, v: set_resource_limit(t, v),
        "heal":  lambda t: set_resource_limit(t, "128Mi"),
        "values": {"low": "48Mi", "medium": "32Mi", "high": "24Mi"},
        "weight": {"low": 1, "medium": 2, "high": 2},
    },
    "payment-decline-spike": {
        "description": "Spike payment decline rate",
        "targets": ["payment-service"],
        "apply": lambda t, v: set_env(t, "PAYMENT_FAILURE_RATE", str(v)),
        "heal":  lambda t: set_env(t, "PAYMENT_FAILURE_RATE", "0.05"),
        "values": {"low": 0.20, "medium": 0.50, "high": 0.80},
        "weight": {"low": 2, "medium": 3, "high": 2},
    },
    "replica-scale-down": {
        "description": "Scale deployment to 0 replicas",
        "targets": ["store-api", "cart-service", "checkout-service", "payment-service"],
        "apply": lambda t, v: scale_deployment(t, 0),
        "heal":  lambda t: scale_deployment(t, 1),
        "values": {"low": 0, "medium": 0, "high": 0},
        "weight": {"low": 0, "medium": 1, "high": 2},
    },
}

# ── Kubectl Helpers ──────────────────────────────────────────────
def kubectl(*args):
    cmd = ["kubectl", "-n", NAMESPACE] + list(args)
    logger.info(f"  → {' '.join(cmd)}")
    if DRY_RUN:
        logger.info("  [DRY RUN] skipped")
        return True
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        if result.returncode != 0:
            logger.error(f"  ✗ {result.stderr.strip()}")
            return False
        return True
    except Exception as e:
        logger.error(f"  ✗ {e}")
        return False

def set_env(deployment, key, value):
    return kubectl("set", "env", f"deployment/{deployment}", f"{key}={value}")

def kill_pod(deployment):
    return kubectl("delete", "pod", "-l", f"app={deployment}", "--force", "--grace-period=0")

def scale_deployment(deployment, replicas):
    return kubectl("scale", f"deployment/{deployment}", f"--replicas={replicas}")

def set_resource_limit(deployment, memory):
    return kubectl("set", "resources", f"deployment/{deployment}",
                    f"--limits=memory={memory}", "-c", deployment)

# ── Engine ───────────────────────────────────────────────────────
active_faults = {}  # {fault_key: (fault_name, target)}

def pick_random_fault():
    """Select a weighted random fault based on intensity."""
    candidates = []
    weights = []
    for name, spec in FAULTS.items():
        w = spec["weight"].get(INTENSITY, 0)
        if w > 0:
            for target in spec["targets"]:
                key = f"{name}:{target}"
                if key not in active_faults:
                    candidates.append((name, target))
                    weights.append(w)
    if not candidates:
        return None, None
    return random.choices(candidates, weights=weights, k=1)[0]

def inject_fault():
    """Inject a random fault."""
    name, target = pick_random_fault()
    if not name:
        logger.info("No faults available to inject (all active)")
        return
    spec = FAULTS[name]
    value = spec["values"][INTENSITY]
    key = f"{name}:{target}"

    logger.info(f"🔥 INJECT [{name}] on {target} (value={value})")
    spec["apply"](target, value)
    active_faults[key] = (name, target, datetime.utcnow())

def heal_fault(key=None):
    """Heal a specific or random active fault."""
    if not active_faults:
        logger.info("No active faults to heal")
        return
    if key is None:
        key = random.choice(list(active_faults.keys()))

    name, target, _ = active_faults.pop(key)
    spec = FAULTS[name]
    logger.info(f"💚 HEAL [{name}] on {target}")
    spec["heal"](target)

def heal_all():
    """Heal all active faults."""
    for key in list(active_faults.keys()):
        heal_fault(key)

# ── Interval Config ──────────────────────────────────────────────
INTERVALS = {
    "low":    {"inject": 120, "heal": 60,  "max_active": 1},
    "medium": {"inject": 60,  "heal": 90,  "max_active": 3},
    "high":   {"inject": 30,  "heal": 120, "max_active": 5},
}

def run_autonomous():
    """Run chaos engine in autonomous mode."""
    cfg = INTERVALS[INTENSITY]
    logger.info(f"🎲 Chaos Engine started — intensity={INTENSITY}, inject_every={cfg['inject']}s, max_active={cfg['max_active']}")

    last_inject = time.time()
    last_heal   = time.time()

    try:
        while True:
            now = time.time()

            # Inject
            if now - last_inject >= cfg["inject"] and len(active_faults) < cfg["max_active"]:
                inject_fault()
                last_inject = now

            # Heal (probability-based)
            if now - last_heal >= cfg["heal"] and active_faults:
                if random.random() < 0.5:
                    heal_fault()
                last_heal = now

            # Status
            if active_faults:
                active_list = ", ".join(f"{k}" for k in active_faults)
                logger.info(f"📊 Active faults ({len(active_faults)}): {active_list}")

            time.sleep(15)  # Check every 15s

    except KeyboardInterrupt:
        logger.info("\n🛑 Shutting down — healing all faults...")
        heal_all()
        logger.info("✅ All faults healed. Goodbye.")

# ── CLI ──────────────────────────────────────────────────────────
def main():
    import argparse
    parser = argparse.ArgumentParser(description="SentinelOS Lab Chaos Engine")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("run", help="Run autonomous chaos loop")
    sub.add_parser("heal-all", help="Heal all faults")
    sub.add_parser("status", help="Show active faults")

    inject_p = sub.add_parser("inject", help="Inject a specific fault")
    inject_p.add_argument("fault", choices=list(FAULTS.keys()))
    inject_p.add_argument("target", help="Target deployment name")

    heal_p = sub.add_parser("heal", help="Heal a specific fault")
    heal_p.add_argument("fault", choices=list(FAULTS.keys()))
    heal_p.add_argument("target", help="Target deployment name")

    args = parser.parse_args()

    if args.command == "run":
        run_autonomous()
    elif args.command == "heal-all":
        # Read active faults from all deployments and reset
        for name, spec in FAULTS.items():
            for target in spec["targets"]:
                spec["heal"](target)
        logger.info("✅ All faults reset")
    elif args.command == "status":
        logger.info(f"Active faults: {len(active_faults)}")
        for k, v in active_faults.items():
            logger.info(f"  {k} — since {v[2].isoformat()}")
    elif args.command == "inject":
        spec = FAULTS[args.fault]
        if args.target not in spec["targets"]:
            logger.error(f"Invalid target. Valid: {spec['targets']}")
            sys.exit(1)
        value = spec["values"][INTENSITY]
        logger.info(f"🔥 INJECT [{args.fault}] on {args.target}")
        spec["apply"](args.target, value)
    elif args.command == "heal":
        spec = FAULTS[args.fault]
        logger.info(f"💚 HEAL [{args.fault}] on {args.target}")
        spec["heal"](args.target)
    else:
        parser.print_help()

if __name__ == "__main__":
    main()
