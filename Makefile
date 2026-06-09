# Tour Agent — root orchestrator.
#
# All targets are local-dev focused and assume docker compose v2.
# Override at the CLI:  `make dev-restart svc=agent-api`
#
# Conventions:
#   - Targets are phony.
#   - Service names match docker-compose.yml service keys.
#   - `set -e` is implicit per recipe line; chain with `&&` where ordering
#     matters across lines.

SHELL := /bin/bash

COMPOSE        ?= docker compose
COMPOSE_FILE   ?= docker-compose.yml
ENV_FILE       ?= .env

# Default service for `dev-restart` / `dev-shell` so the user gets a useful
# error rather than a silent no-op when they forget `svc=`.
svc ?=

HTTP_SERVICES  := agent-api travel-catalog fake-irix chat-widget

.DEFAULT_GOAL := help

.PHONY: help
help: ## Show this help.
	@awk 'BEGIN {FS = ":.*##"; printf "Targets:\n"} /^[a-zA-Z_-]+:.*##/ {printf "  \033[36m%-22s\033[0m %s\n", $$1, $$2}' $(MAKEFILE_LIST)

# -- Bring-up ----------------------------------------------------------------

.PHONY: dev-up
dev-up: $(ENV_FILE) ## Build + start the full stack, wait for healthchecks, run migrations.
	$(COMPOSE) up -d --build --wait
	$(MAKE) migrate-catalog
	$(MAKE) migrate-agent
	@echo
	@echo "Stack is up. Try:  make smoke   or open  http://localhost:5173"

.PHONY: dev-down
dev-down: ## Stop containers, keep volumes.
	$(COMPOSE) down

.PHONY: dev-clean
dev-clean: ## Stop containers + remove volumes (FRESH postgres init, fake-irix state, redis).
	$(COMPOSE) down -v --remove-orphans

.PHONY: dev-ps
dev-ps: ## Show running containers + health.
	$(COMPOSE) ps

.PHONY: dev-logs
dev-logs: ## Tail multiplexed logs for the whole stack (Ctrl-C to exit).
	$(COMPOSE) logs -f --tail=100

.PHONY: dev-restart
dev-restart: ## Restart one service.  Usage: make dev-restart svc=agent-api
	@if [ -z "$(svc)" ]; then echo "Usage: make dev-restart svc=<service>"; exit 2; fi
	$(COMPOSE) restart $(svc)

.PHONY: dev-shell
dev-shell: ## Exec into a running service.  Usage: make dev-shell svc=agent-api
	@if [ -z "$(svc)" ]; then echo "Usage: make dev-shell svc=<service>"; exit 2; fi
	$(COMPOSE) exec $(svc) /bin/sh -c 'command -v bash >/dev/null && exec bash || exec sh'

# -- Migrations + seed -------------------------------------------------------

.PHONY: migrate-agent
migrate-agent: ## Run Alembic migrations inside the agent-api container.
	$(COMPOSE) exec -T agent-api alembic upgrade head

.PHONY: migrate-catalog
migrate-catalog: ## Run Django migrations inside the travel-catalog container.
	$(COMPOSE) exec -T travel-catalog python manage.py migrate --noinput

.PHONY: seed-ingest
seed-ingest: ## Kick a one-shot ingestion run against fake-irix (Celery .delay).
	$(COMPOSE) exec -T data-ingestion python -c "from ingest.tasks import sync_irix_catalog; sync_irix_catalog.delay()"

# scripts/data/<file>.zip is mounted at /seed in the data-ingestion container.
# Override the archive with: make seed-archive ZIP=scripts/data/<other>.zip
ZIP ?= scripts/data/mapping-data-24032026.zip
.PHONY: seed-archive
seed-archive: ## Offline-seed catalog_db (countries/cities/locations) from an IRIX archive zip — no HTTP needed.
	$(COMPOSE) exec -T data-ingestion python -m ingest.scripts.seed_from_archive /seed/$(notdir $(ZIP))

# Trip-bot's hotels table (~788k IRIX hotel master rows) is imported in
# ~/projects/trip-bot. Override the source via TRIP_BOT_URL or pass extra args.
TRIP_BOT_URL ?= postgresql://app:app@host.docker.internal:65432/trip_bot
.PHONY: migrate-tripbot-hotels
migrate-tripbot-hotels: ## One-shot migrate hotels from trip-bot (sibling project) into catalog_hotels. Idempotent.
	$(COMPOSE) exec -T -e TRIP_BOT_DATABASE_URL=$(TRIP_BOT_URL) data-ingestion \
	  python -m ingest.scripts.migrate_from_trip_bot $(ARGS)

# -- Smoke -------------------------------------------------------------------

.PHONY: smoke
smoke: ## Curl /healthz on every HTTP service. Fails non-zero on any miss.
	@bash infra/scripts/smoke.sh

# -- Internal helpers --------------------------------------------------------

$(ENV_FILE):
	@echo "ERROR: $(ENV_FILE) not found. Run: cp .env.example $(ENV_FILE)"; exit 2
