# Phase 12: Production Persistence + Deployment

Phase 12 hardens Wenda OS for local and intranet operation. It keeps SQLite as the default persistence layer and does not add SaaS multi-tenancy, a plugin market, remote MCP execution, or a required PostgreSQL dependency.

## Implemented

- SQLite migration manager with `schema_migrations`.
- Boot-time migration application for state-store and graph-store indexes.
- State export/import APIs using the existing SQLite JSON state store and graph tables.
- Import dry-run by default.
- Local backup and restore APIs backed by JSON export plus SQLite file copies.
- Liveness, readiness, and JSON metrics endpoints.
- Readiness checks for state DB, graph DB, console static file, default identity scope, required tools, and migration versions.
- Deployment profile settings for `local`, `dev`, and `intranet`.
- Env-driven state DB, graph DB, backup dir, log level, host, and port.
- Dockerfile and docker-compose health checks using `/api/health/ready`.
- Structured JSON logging for intranet/production-like profiles.

## Placeholder

- PostgreSQL is documented as a future adapter and is not a default dependency.
- Backup/restore is local filesystem only.
- Metrics are JSON snapshots, not a full monitoring stack.
- Restore updates durable stores; long-lived in-memory app state should be restarted after restore for full cache hydration.

## Planned

- SQLite migration files with richer migration metadata.
- PostgreSQL adapter and migration parity.
- backup signing, retention policy, and restore previews.
- Prometheus-compatible metrics if needed.
- production container hardening and deployment examples for intranet environments.

## APIs

- `POST /api/admin/state/export`
- `POST /api/admin/state/import`
- `POST /api/admin/backups`
- `GET /api/admin/backups`
- `POST /api/admin/backups/{backup_id}/restore`
- `GET /api/health/live`
- `GET /api/health/ready`
- `GET /api/metrics`

## Environment

- `WENDA_OS_PROFILE=local|dev|intranet`
- `WENDA_OS_HOST=127.0.0.1`
- `WENDA_OS_PORT=18080`
- `WENDA_OS_STATE_DB_PATH=data/wenda_os.sqlite3`
- `WENDA_OS_GRAPH_DB_PATH=data/wenda_graph.sqlite3`
- `WENDA_OS_BACKUP_DIR=data/backups`
- `WENDA_OS_LOG_LEVEL=INFO`

## Operational Notes

- State export includes state objects and graph rows.
- Import is dry-run unless `dry_run=false` is explicitly set.
- Backups do not claim secure deletion or forensic recovery guarantees.
- Restore is intended as a local operational recovery tool. Restart the backend after restore when running a long-lived process.
