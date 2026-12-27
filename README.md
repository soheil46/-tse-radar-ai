# TSE Radar AI

A modular, data-quality-first backend foundation for Iranian market data. The initial release
provides configuration, PostgreSQL persistence, health checks, data-source contracts, and TSETMC
and Codal adapter scaffolds. It does **not** connect to live sources or calculate rankings,
investment scores, trading signals, or entry/exit levels.

## Requirements

- Python 3.12+
- [`uv`](https://docs.astral.sh/uv/)
- Docker with Docker Compose (or a compatible PostgreSQL 16 instance)

## Local setup

```bash
cp .env.example .env
uv sync --locked --extra dev
docker compose up -d --wait postgres
uv run alembic upgrade head
uv run uvicorn tse_radar.main:app --reload
```

The API listens on `http://127.0.0.1:8000`. Liveness is available at `/health/live`; readiness at
`/health/ready` checks the database and returns HTTP 503 when it cannot be reached.

Run tests and static checks:

```bash
uv run pytest
uv run ruff check .
uv run ruff format --check .
```

The standard suite uses SQLite for ORM and API tests. PostgreSQL-specific identifier-overlap tests
are in `tests/postgres/`; run them against a dedicated PostgreSQL test database after applying
migrations:

```bash
docker compose exec postgres createdb -U tse_radar tse_radar_test
export TSE_RADAR_DATABASE_URL=postgresql+psycopg://tse_radar:tse_radar_local@localhost:5432/tse_radar_test
export TSE_RADAR_TEST_DATABASE_URL="$TSE_RADAR_DATABASE_URL"
uv run alembic upgrade head
uv run pytest
uv run pytest tests/postgres
```

The initial migration enables PostgreSQL's `btree_gist` extension for validity-range exclusion.
The migration role must have permission to create that extension.

## Configuration

Settings are read from `TSE_RADAR_`-prefixed environment variables and `.env` for local
development. `TSE_RADAR_DATABASE_URL` is the application and Alembic connection URL. The
`POSTGRES_DB`, `POSTGRES_USER`, and `POSTGRES_PASSWORD` variables only initialize the local
Compose service; they are not used by application configuration. `TSE_RADAR_TEST_DATABASE_URL`
points the PostgreSQL-specific tests at a dedicated test database. See `.env.example` for
supported settings. Do not commit `.env` or put production credentials in source control. Provider
base URLs are intentionally unset until their current official interfaces have been verified; the
adapters do not make network requests in this stage.
The [Stage 2A live-source verification report](docs/live-data-source-verification-stage-2a.md)
records the current DNS blocker and which endpoint behaviors remain unverified.

The PostgreSQL Compose service uses a local-development password from `.env.example`. Replace it
for any shared or deployed environment. Persistent local data is stored in the Compose
`postgres_data` volume.

## Data integrity and provenance

`source_payloads` deduplicates immutable payload content per source and dataset. `source_records`
stores each retrieval event separately, including repeated fetches of identical content, and
normalized records reference a specific event. Daily market prices are versioned; only validated
(`fresh` or `stale`) revisions can be marked current, and a partial unique index allows at most one
current revision per instrument/source/trading day. Prior revisions remain available.

Industries are represented by classification-system/code pairs with optional parent and metadata.
Provider instrument identifiers are scoped to a source, identifier type, and optional scope; ticker
strings and external IDs are not assumed globally unique. PostgreSQL rejects overlapping effective
date ranges that assign the same provider/type/scope/external ID to multiple instruments. Exchanges
are normalized into their own table and referenced by instruments and instrument history. Validation
results, ingestion failures, and dataset freshness are stored explicitly. Dataset states include
`unknown`, `fresh`, `stale`, `missing`, and `unreliable`; the foundation does not substitute
invented values when data is absent. Test fixtures, if added for parser tests, must be clearly
identified as fixtures and never presented as live market data.

## Architecture

- `collection/` owns provider contracts and source-specific adapters.
- `validation/` owns quality checks and explicit quality issue types.
- `repositories/` isolates persistence interfaces from collection and API code.
- `db/` owns SQLAlchemy mappings and database sessions; `migrations/` owns schema history.
- `services/` coordinates ingestion and dataset health; `api/` exposes health endpoints.
- `domain/` contains source-independent types, including status and instrument concepts.

Stable internal instrument IDs separate an instrument's identity from its current ticker.
`instrument_history` records effective-dated symbol, exchange, industry, name, and activity
changes. `instrument_identifiers` maps provider-specific IDs to those stable instruments without
requiring ticker uniqueness. Future dataset families (market flows, investor-type transactions,
financial statements, monthly company operations, and macroeconomic indicators) can use the
shared source payloads, retrieval events, ingestion runs, and quality tracking without being
implemented in this foundation.

## Migrations

Create a new migration after model changes with:

```bash
uv run alembic revision --autogenerate -m "describe change"
uv run alembic upgrade head
```

Review autogenerated migrations before applying them to shared environments.
