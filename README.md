# Distributed Cache

HTTP API for a distributed key-value cache backed by Redis. Implements CRC16 hash slot routing (same as Redis Cluster) with a single-node Redis backing store.

## Stack

- **Python 3.12** + **FastAPI** — async HTTP framework
- **Redis 7** — in-memory key-value store with native TTL
- **redis[hiredis]** — async Redis client with C parser
- **Docker Compose** — local development & deployment

## Quick Start

```bash
# Start the full stack (app + redis)
docker compose up --build

# The API is available at http://localhost:8010
curl http://localhost:8010/healthz
# → {"status":"ok"}
```

## API

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/healthz` | Health check |
| `PUT` | `/cache/{key}` | Store a value (optional TTL) |
| `GET` | `/cache/{key}` | Retrieve a value |
| `DELETE` | `/cache/{key}` | Delete a key (idempotent) |
| `POST` | `/cache/mget` | Batch retrieve keys |
| `POST` | `/cache/mset` | Batch store keys |
| `GET` | `/cache/{key}/ttl` | Query remaining TTL |
| `PUT` | `/cache/{key}/ttl` | Extend/shorten TTL |

### Examples

```bash
# Store with 300s TTL
curl -X PUT http://localhost:8010/cache/mykey \
  -H 'Content-Type: application/json' \
  -d '{"value": "hello", "ttl_seconds": 300}'

# Retrieve
curl http://localhost:8010/cache/mykey

# Multi-get
curl -X POST http://localhost:8010/cache/mget \
  -H 'Content-Type: application/json' \
  -d '{"keys": ["key1", "key2"]}'

# Check TTL
curl http://localhost:8010/cache/mykey/ttl

# Extend TTL
curl -X PUT http://localhost:8010/cache/mykey/ttl \
  -H 'Content-Type: application/json' \
  -d '{"ttl_seconds": 600}'
```

## Development

```bash
# Install with dev dependencies
pip install -e ".[dev]"

# Run white-box tests
pytest tests/ -v

# Run black-box acceptance tests (requires running stack)
cd verify
pip install -r <(echo -e "pytest\nhttpx")
pytest acceptance/ -v --api-base-url http://localhost:8010
```

## Configuration

All configuration is environment-driven via `pydantic-settings`. See `.env.example` for all options.

| Variable | Default | Description |
|----------|---------|-------------|
| `REDIS_HOST` | `redis` | Redis hostname |
| `REDIS_PORT` | `6379` | Redis port |
| `REDIS_DB` | `0` | Redis database index |
| `REDIS_MAX_CONNECTIONS` | `10` | Connection pool size |
| `REDIS_SOCKET_TIMEOUT` | `5.0` | Redis socket timeout (seconds) |
| `CLUSTER_NODES` | `redis-0:redis:6379:leader` | Node config for slot map |
| `CLUSTER_SLOTS` | `0-16383:redis-0` | Slot range ownership |
| `APP_HOST` | `0.0.0.0` | Bind address |
| `APP_PORT` | `8000` | In-container port (override host port via `APP_PORT` env) |

## Project Layout

```
├── src/distributed_cache/   # Application code
│   ├── main.py              # FastAPI app factory + lifespan
│   ├── config.py            # pydantic-settings config
│   ├── redis_client.py      # Async Redis connection pool
│   ├── models/              # SlotMap, CRC16, NodeConfig
│   ├── schemas/             # Pydantic request/response DTOs
│   ├── routers/             # HTTP layer (thin)
│   └── services/            # Business logic
├── tests/                   # White-box unit tests
├── verify/acceptance/       # Black-box acceptance tests
├── Dockerfile               # Multi-stage Docker build
├── docker-compose.yml       # App + Redis
└── .env.example             # All config vars documented
```
