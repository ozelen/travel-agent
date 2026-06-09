# Infra

Infrastructure-as-code for Tour Agent.

> Status: Placeholder folder. No Terraform code yet. Real modules will arrive in a later work item once service skeletons confirm runtime needs.

## Ownership & Purpose

Per [ADR-0001](../README.md#architecture-overview), infrastructure targets **AWS**, provisioned with **Terraform**, with services running on **ECS**. The likely resource set is:

- AWS ECS (Fargate) for Agent API, Travel Catalog, Data Ingestion workers.
- AWS RDS (Postgres) — logically partitioned per bounded context (Agent vs Catalog vs price cache vs vector/search).
- AWS ElastiCache (Redis) — short-lived session state, idempotency keys, rate limits, streaming coordination.
- A RabbitMQ-compatible broker for Celery async work (Amazon MQ for RabbitMQ, or self-managed).
- AWS S3 for static assets, exports, and ingestion staging.
- AWS CloudWatch for logs/metrics; X-Ray or OpenTelemetry collector for traces (per TA-010).
- AWS Secrets Manager for provider credentials, LLM keys, and DB secrets.
- AWS IAM with per-service task roles; least-privilege boundaries between services.

## Hard Boundaries

- **No real cloud resources are chosen in this work item (TA-001).** This folder only documents intent.
- Provider credentials, LLM API keys, and database secrets never live in this repo — they live in AWS Secrets Manager.
- Bounded-context separation (Agent vs Catalog vs ingestion) must be reflected at the IAM and network policy level, not just at the application layer.

## Proposed Layout (for a later work item)

```
infra/
  envs/
    dev/
    staging/
    prod/
  modules/
    network/          # VPC, subnets, security groups
    ecs-cluster/
    ecs-service/      # reusable per-service module
    rds-postgres/
    elasticache-redis/
    mq-rabbitmq/
    s3-bucket/
    secrets/
    observability/    # CloudWatch, OTel collector
  README.md
```

## Placeholder Commands

| Command | Placeholder |
|---|---|
| Format | `terraform fmt -recursive` (TBD) |
| Lint | `tflint` (TBD) |
| Validate | `terraform validate` per env (TBD) |
| Plan | `terraform -chdir=envs/<env> plan` (TBD) |
| Apply | `terraform -chdir=envs/<env> apply` (TBD, gated) |

## Open Questions

- Single-account vs multi-account AWS layout per env.
- Self-managed RabbitMQ vs Amazon MQ.
- Where vector/search storage lives (RDS pgvector vs OpenSearch vs managed) — see ADR-0001 and TA-008.
- Whether dev runs entirely on docker-compose locally (TA-009) and only staging/prod use AWS.
- CI/CD provider and how it interacts with Terraform state.

## Local dev

Local development runs on `docker compose`, not on AWS. The compose file at
the repo root brings up every service plus shared infra (Postgres, Redis,
RabbitMQ, fake-irix). Full walkthrough lives in [`docs/local-dev.md`](../docs/local-dev.md);
the quick reference:

```sh
cp .env.example .env
make dev-up      # build + start + healthcheck + migrate
make smoke       # /healthz across all HTTP services
make dev-clean   # nuke containers + volumes (resets postgres init)
```

Files this folder owns for local dev:

- `docker/postgres/init.sql` — creates `agent_db` + `catalog_db` on first
  postgres boot. Re-runs only against an empty data volume.
- `docker/rabbitmq/definitions.json` — optional declarative vhost/user seed
  for the management plugin.
- `docker/fake-irix/` — Dockerfile + fixtures owned by TA-014.
- `scripts/smoke.sh` — POSIX shell, exits non-zero if any HTTP service is
  unhealthy. Called by `make smoke`.

Observability containers (Prometheus, Grafana, Jaeger, OTel Collector) are
defined in `docker-compose.override.example.yml` at the repo root, not here,
and stay opt-in. See [`docs/observability/`](../docs/observability/) for the
design.
