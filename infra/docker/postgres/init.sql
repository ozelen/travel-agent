-- Tour Agent — Postgres bootstrap.
--
-- Runs once, when the postgres data volume is empty (see
-- docker-entrypoint-initdb.d behaviour). The compose file already creates the
-- `app` superuser via POSTGRES_USER/POSTGRES_PASSWORD; this script just adds
-- the two logical databases each service owns.
--
-- IMPORTANT: editing this file does NOT re-run it against an existing volume.
-- Run `make dev-clean` first if you want a fresh init.

-- Agent API durable store: conversations, memory, llm_usage_event ledger.
CREATE DATABASE agent_db
    WITH OWNER = app
         ENCODING = 'UTF8'
         LC_COLLATE = 'C'
         LC_CTYPE = 'C'
         TEMPLATE = template0;

-- Travel Catalog domain: providers, hotels, flights, price_cache, mcp audit.
CREATE DATABASE catalog_db
    WITH OWNER = app
         ENCODING = 'UTF8'
         LC_COLLATE = 'C'
         LC_CTYPE = 'C'
         TEMPLATE = template0;

GRANT ALL PRIVILEGES ON DATABASE agent_db TO app;
GRANT ALL PRIVILEGES ON DATABASE catalog_db TO app;

-- Per-DB connect/usage grants (defensive — `app` is already owner).
\connect agent_db
GRANT ALL ON SCHEMA public TO app;

\connect catalog_db
GRANT ALL ON SCHEMA public TO app;
-- pgvector / postgis are NOT enabled here on purpose; ADR-0001 has not
-- decided where vector storage lives yet (Open Question). Add the extension
-- in a service migration once that decision lands.
