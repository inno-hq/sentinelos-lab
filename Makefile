.PHONY: up down build status chaos-on chaos-off logs heal-all clean help port-forward port-forward-stop wire-plugins wire-plugins-stop wire-plugins-status

PROFILE ?= sentinelos-lab

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | sort | awk 'BEGIN {FS = ":.*?## "}; {printf "\033[36m%-20s\033[0m %s\n", $$1, $$2}'

up: ## Bootstrap the entire lab (minikube + images + deploy)
	@bash scripts/lab-up.sh

down: ## Tear down the lab (delete minikube profile)
	@bash scripts/lab-down.sh

build: ## Rebuild Docker images inside minikube
	@bash scripts/build-images.sh

deploy: ## Re-apply all K8s manifests (after code changes)
	kubectl --context=$(PROFILE) apply -f k8s/namespaces.yaml
	kubectl --context=$(PROFILE) apply -f infrastructure/postgresql/deployment.yaml
	kubectl --context=$(PROFILE) apply -f infrastructure/redis/deployment.yaml
	kubectl --context=$(PROFILE) apply -f infrastructure/redpanda/deployment.yaml
	kubectl --context=$(PROFILE) apply -f infrastructure/monitoring/prometheus-config.yaml
	kubectl --context=$(PROFILE) apply -f infrastructure/monitoring/alertmanager-config.yaml
	kubectl --context=$(PROFILE) apply -f infrastructure/monitoring/grafana-dashboards.yaml
	kubectl --context=$(PROFILE) apply -f infrastructure/monitoring/deployment.yaml
	kubectl --context=$(PROFILE) apply -f k8s/store-api.yaml
	kubectl --context=$(PROFILE) apply -f k8s/cart-service.yaml
	kubectl --context=$(PROFILE) apply -f k8s/checkout-service.yaml
	kubectl --context=$(PROFILE) apply -f k8s/payment-service.yaml
	kubectl --context=$(PROFILE) apply -f k8s/web-storefront.yaml
	kubectl --context=$(PROFILE) apply -f chaos/deployment.yaml

redeploy: build deploy ## Rebuild images and redeploy
	kubectl --context=$(PROFILE) -n ecommerce rollout restart deploy/store-api deploy/cart-service deploy/checkout-service deploy/payment-service deploy/web-storefront

status: ## Show pod status for all namespaces
	@echo "━━━ ecommerce ━━━"
	@kubectl --context=$(PROFILE) -n ecommerce get pods -o wide
	@echo ""
	@echo "━━━ monitoring ━━━"
	@kubectl --context=$(PROFILE) -n monitoring get pods -o wide

chaos-on: ## Enable autonomous chaos engine (medium intensity)
	kubectl --context=$(PROFILE) -n ecommerce scale deploy/chaos-engine --replicas=1
	@echo "🔥 Chaos engine activated"

chaos-off: ## Disable chaos engine and heal all faults
	kubectl --context=$(PROFILE) -n ecommerce scale deploy/chaos-engine --replicas=0
	@echo "Healing all faults..."
	@python chaos/engine.py heal-all 2>/dev/null || true
	@echo "💚 Chaos engine deactivated"

heal-all: ## Reset all fault injection env vars
	@for svc in store-api cart-service checkout-service payment-service; do \
		kubectl --context=$(PROFILE) -n ecommerce set env deploy/$$svc LATENCY_MS=0 ERROR_RATE=0.0 FAIL_DB=false FAIL_REDIS=false FAIL_KAFKA=false 2>/dev/null || true; \
	done
	@kubectl --context=$(PROFILE) -n ecommerce set env deploy/payment-service PAYMENT_FAILURE_RATE=0.05 2>/dev/null || true
	@echo "💚 All faults healed"

logs: ## Tail logs from all e-commerce services
	kubectl --context=$(PROFILE) -n ecommerce logs -f -l component=service --all-containers --max-log-requests=10

storefront: ## Open the storefront in browser
	minikube -p $(PROFILE) service web-storefront -n ecommerce

grafana: ## Port-forward Grafana to localhost:3001
	@echo "🔗 Grafana at http://localhost:3001  (admin / sentinelos)"
	kubectl --context=$(PROFILE) -n monitoring port-forward svc/grafana 3001:3000

prometheus: ## Port-forward Prometheus to localhost:9090
	kubectl --context=$(PROFILE) -n monitoring port-forward svc/prometheus 9090:9090

port-forward: ## Start all port-forwards in background (Grafana, Prometheus, SentinelOS)
	@echo "Starting port-forwards..."
	@kubectl --context=$(PROFILE) -n monitoring port-forward svc/grafana 3001:3000 &>/dev/null &
	@kubectl --context=$(PROFILE) -n monitoring port-forward svc/prometheus 9090:9090 &>/dev/null &
	@kubectl --context=$(PROFILE) -n sentinelos port-forward svc/sentinel-core 8000:8000 &>/dev/null 2>&1 &
	@kubectl --context=$(PROFILE) -n sentinelos port-forward svc/sentinel-web 8080:3000 &>/dev/null 2>&1 &
	@sleep 2
	@echo ""
	@echo "  📊 Grafana:         http://localhost:3001  (admin / sentinelos)"
	@echo "  📈 Prometheus:      http://localhost:9090"
	@echo "  🧠 SentinelOS API:  http://localhost:8000/health"
	@echo "  🖥  SentinelOS Web:  http://localhost:8080"
	@echo ""
	@echo "  Stop with: make port-forward-stop"

port-forward-stop: ## Kill all kubectl port-forward processes
	@pkill -f "kubectl.*port-forward" 2>/dev/null || true
	@echo "🛑 All port-forwards stopped"

wire-plugins: ## Port-forward infra services + start all 5 production plugins
	@bash scripts/start-plugins.sh

wire-plugins-stop: ## Stop all plugin processes and infra port-forwards
	@bash scripts/stop-plugins.sh

wire-plugins-status: ## Show which plugin ports are listening
	@echo "── Plugin gRPC ports ──────────────────────────────────"
	@for port in 50053 50054 50055 50056 50057; do \
		name=""; \
		case $$port in \
			50053) name="kubernetes-plugin";; \
			50054) name="prometheus-plugin";; \
			50055) name="postgresql-plugin";; \
			50056) name="redis-plugin";; \
			50057) name="kafka-plugin";; \
		esac; \
		if lsof -iTCP:$$port -sTCP:LISTEN &>/dev/null 2>&1; then \
			echo "  ✅ $$name :$$port  LISTENING"; \
		else \
			echo "  ❌ $$name :$$port  NOT running"; \
		fi; \
	done
	@echo ""
	@echo "── Infra port-forwards ────────────────────────────────"
	@for port in 5432 6379 9092 9644 9090; do \
		if lsof -iTCP:$$port -sTCP:LISTEN &>/dev/null 2>&1; then \
			echo "  ✅ :$$port  LISTENING"; \
		else \
			echo "  ❌ :$$port  NOT forwarded"; \
		fi; \
	done

clean: ## Remove all sentinelos-lab Docker images from minikube
	@eval $$(minikube -p $(PROFILE) docker-env) && \
	docker images --format '{{.Repository}}:{{.Tag}}' | grep sentinelos-lab | xargs -r docker rmi || true
	@echo "🧹 Images cleaned"
