# SentinelOS Production Lab

> **A miniature Amazon.com** — real microservices, real databases, real event streaming, real chaos — all running inside a Kubernetes cluster on a single laptop.

This lab creates a fully containerized e-commerce platform that SentinelOS monitors, detects incidents on, and helps remediate. It's the proving ground where SentinelOS demonstrates real-world value.

## Architecture

```
┌──────────────────────────────────────────────────────────────────────────┐
│                     Minikube Cluster (sentinelos-lab)                      │
│                                                                            │
│  ┌─── ecommerce namespace ─────────────────────────────────────────────┐ │
│  │                                                                      │ │
│  │   [Web Storefront] → [Store API] → [Cart Service] → [Checkout]      │ │
│  │                           │              │              │            │ │
│  │                           ▼              ▼              ▼            │ │
│  │                     [PostgreSQL]     [Redis]     [Payment Service]   │ │
│  │                                                       │              │ │
│  │              ◄──── [Redpanda / Kafka] ────►           │              │ │
│  └──────────────────────────────────────────────────────────────────────┘ │
│                                                                            │
│  ┌─── monitoring namespace ───┐  ┌─── sentinelos namespace ────────────┐ │
│  │  Prometheus + Alertmanager │──│  sentinel-core (receives alerts)     │ │
│  │  Grafana (dashboards)      │  │  sentinel-web  (mission control)    │ │
│  └────────────────────────────┘  │  sentinel-plugins (6x gRPC)         │ │
│                                   └────────────────────────────────────┘ │
│  ┌─── chaos namespace ────────┐                                         │
│  │  Chaos Engine (random)      │                                         │
│  └─────────────────────────────┘                                         │
└──────────────────────────────────────────────────────────────────────────┘
```

## Services

| Service | Tech | Port | Description |
|---------|------|------|-------------|
| **store-api** | Python FastAPI | 8001 | Product catalog, search, inventory |
| **cart-service** | Python FastAPI | 8002 | Shopping cart backed by Redis |
| **checkout-service** | Python FastAPI | 8003 | Order processing, inventory reservation |
| **payment-service** | Python FastAPI | 8004 | Payment processing via Kafka events |
| **web-storefront** | Static HTML/JS | 8080 | Customer-facing shopping UI |

## Infrastructure

| Component | Version | Purpose |
|-----------|---------|---------|
| PostgreSQL | 15 | Product catalog, orders, payments |
| Redis | 7 | Cart sessions, rate limiting |
| Redpanda | Latest | Kafka-compatible event streaming (512 MB, no JVM) |
| Prometheus | Latest | Metrics scraping (15s interval) |
| Alertmanager | Latest | Alert evaluation → SentinelOS webhook |
| Grafana | Latest | Real-time dashboards |

## Quick Start

```bash
# Prerequisites: docker, minikube, kubectl, helm

# Bootstrap the entire lab (includes auto port-forwards)
sentinel lab up
# OR
make up

# Check everything is running
sentinel lab status

# If port-forwards died, restart them
make port-forward

# Access points:
#   🛍  Storefront:       http://localhost:8080
#   📊 Grafana:           http://localhost:3001  (admin / sentinelos)
#   📈 Prometheus:        http://localhost:9090
#   🧠 SentinelOS API:   http://localhost:8000/health
#   🖥  SentinelOS Web:   http://localhost:8080

# Start random chaos
sentinel lab chaos start --intensity medium

# Watch SentinelOS detect and respond
open http://localhost:8080

# Stop chaos
sentinel lab chaos stop

# Stop port-forwards
make port-forward-stop

# Tear down
sentinel lab down
```

## Chaos Engine

The lab includes an autonomous chaos engine that randomly injects faults:

| Fault | Target | Effect |
|-------|--------|--------|
| Pod kill | Any service | Kubernetes recreates pod |
| Latency injection | checkout, payment | 2-5 second delays |
| Error rate spike | Any service | 50% HTTP 500 errors |
| DB connection kill | PostgreSQL | Connection pool exhaustion |
| Redis flush | Redis | Cart data loss |
| Bad deploy | checkout | Deploy buggy image |
| Kafka consumer lag | payment | Event processing backlog |
| CPU spike | Any pod | Resource pressure |

## Project Structure

```
sentinelos-lab/
├── services/              # E-commerce microservices
│   ├── store-api/
│   ├── cart-service/
│   ├── checkout-service/
│   ├── payment-service/
│   └── web-storefront/
├── infrastructure/        # Database, cache, streaming, monitoring
│   ├── postgresql/
│   ├── redis/
│   ├── redpanda/
│   └── monitoring/
├── chaos/                 # Chaos engine
├── k8s/                   # Kubernetes manifests
└── scripts/               # Bootstrap and teardown scripts
```

## Related Repositories

| Repository | Purpose |
|-----------|---------|
| [sentinelos](https://github.com/inno-hq/sentinelos) | Core platform — API, reasoning engine, web UI |
| [sentinelos-plugins](https://github.com/inno-hq/sentinelos-plugins) | gRPC plugins (K8s, Prometheus, PG, Redis, Kafka, GitHub) |
| [sentinelos-foundation](https://github.com/inno-hq/sentinelos-foundation) | Docs, PRDs, business materials |

## License

MIT
