# Deploy — Distributed Cache

## Prerequisites

- Docker Engine 24+ with Compose plugin
- A running Docker daemon

## First Run

```bash
# Clone or cd into the project directory
cd distributed-cache

# Start the stack (app + redis) — host port defaults to 8010
APP_PORT=8010 docker compose up --build -d

# Wait for health checks to pass
sleep 5

# Verify
curl http://localhost:8010/healthz
# → {"status":"ok"}
```

## Environment

The app is configured entirely through environment variables. Copy `.env.example` to `.env` and customise:

```bash
cp .env.example .env
# Edit .env to override defaults
```

For compose, you can also pass `environment:` overrides directly in `docker-compose.yml` (see the included file for examples).

## Port Configuration

The in-container port is always 8000. Override the host-side port via the `APP_PORT` environment variable:

```bash
# Run on host port 9090
APP_PORT=9090 docker compose up -d
```

## Health Checks

Every service has a Docker healthcheck:

- **app**: `curl -sf http://localhost:8000/healthz`
- **redis**: `redis-cli ping`

Compose waits for both to be healthy before declaring the stack ready.

## Stop & Cleanup

```bash
# Stop without removing volumes
docker compose down

# Stop and remove all data volumes (wipes Redis state)
docker compose down -v
```

## Testing

```bash
# White-box tests (no Docker needed)
pip install -e ".[dev]"
pytest tests/ -v

# Black-box acceptance tests (requires running stack)
cd verify
pip install pytest httpx
pytest acceptance/ -v --api-base-url http://localhost:8010
```
