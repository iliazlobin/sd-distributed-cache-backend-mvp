# Deploy — Distributed Cache

Slug: `distributed-cache`

## Prerequisites

- Docker Engine 24+ with Compose plugin (`docker compose version`)
- curl (for healthcheck probes)
- A running Docker daemon

## Quick Start — From Clean Checkout to Running

```bash
# 1. Clone / cd into the project
cd /path/to/distributed-cache

# 2. Copy the env template (optional — built-in defaults work)
cp .env.example .env

# 3. Build and start the stack (app + redis)
#    APP_PORT controls the host-side port; in-container port is always 8000.
APP_PORT=8010 docker compose up --build -d

# 4. Wait for health checks
sleep 5

# 5. Verify the stack is healthy
curl -sf http://localhost:8010/healthz
# → {"status":"ok"}

# 6. Quick functional smoke test
curl -X PUT http://localhost:8010/cache/hello \
  -H 'Content-Type: application/json' \
  -d '{"value": "world", "ttl_seconds": 300}'
# → {"key":"hello","status":"stored"}

curl http://localhost:8010/cache/hello
# → {"key":"hello","value":"world","ttl_seconds":...}
```

## Port Configuration

| Variable | Default | Description |
|----------|---------|-------------|
| `APP_PORT` | `8010` | Host-side port mapped to in-container 8000 |

```bash
# Run on a different port
APP_PORT=9090 docker compose up -d
```

## Environment

The app is configured entirely through environment variables:

```bash
cp .env.example .env
# Edit .env to override defaults — the example has all variable names
```

The `docker-compose.yml`'s `environment:` block sets the critical values
(`REDIS_HOST`, `REDIS_PORT`, `CLUSTER_NODES`, `CLUSTER_SLOTS`). The `.env`
file augments these with optional settings (`REDIS_DB`, `REDIS_MAX_CONNECTIONS`,
`REDIS_SOCKET_TIMEOUT`, `APP_HOST`, `APP_PORT`).

Secrets (`REDIS_PASSWORD`) belong in `.env` — never committed to the repo.

## Health Checks

Every service has a Docker HEALTHCHECK. Compose dependency waits ensure
the stack doesn't start serving before Redis is ready.

| Service | Healthcheck command | Interval |
|---------|-------------------|----------|
| redis | `redis-cli ping` | 3s |
| app | `curl -sf http://localhost:8000/healthz` | 5s |

To manually probe:

```bash
docker inspect --format='{{.State.Health.Status}}' distributed-cache-redis
docker inspect --format='{{.State.Health.Status}}' distributed-cache-app
```

The health endpoint returns `{"status":"ok"}` when Redis is reachable, or
HTTP 503 `{"status":"unhealthy"}` otherwise.

## Logs

```bash
tail -f docker compose logs app
docker compose logs app --tail=100
docker compose logs redis --tail=50
```

## Testing

```bash
# White-box unit tests (no Docker needed)
pip install -e ".[dev]"
pytest tests/ -v
# → 56 passed in 0.30s

# Lint (ruff)
pip install ruff
ruff check src/ tests/ verify/
ruff format --check src/ tests/ verify/

# Black-box acceptance tests (requires running stack on APP_PORT)
cd verify
pip install pytest httpx
pytest acceptance/ -v --api-base-url http://localhost:8010
# → Should match the acceptance test count
```

## CI/CD

Three GitHub Actions workflows live in `.github/workflows/`:

| Workflow | Trigger | What it does |
|----------|---------|-------------|
| `lint.yml` | PR + every push to `main` + daily | `ruff check` + `ruff format --check` |
| `ci.yml` | PR + every push to `main` + daily | Install deps, run unit tests, build Docker image |
| `functional.yml` | PR + every push to `main` + daily | `docker compose up`, run acceptance tests, `docker compose down` |

All three must pass before a PR can merge.

## Stop & Cleanup

```bash
# Stop containers (keeps volumes — Redis data persists)
docker compose down

# Full teardown (wipes all data)
docker compose down --volumes --remove-orphans
```
