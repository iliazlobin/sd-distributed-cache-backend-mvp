# Distributed Cache

[![ci](https://github.com/iliazlobin/sd-distributed-cache-backend-mvp/actions/workflows/ci.yml/badge.svg)](https://github.com/iliazlobin/sd-distributed-cache-backend-mvp/actions/workflows/ci.yml)
[![lint](https://github.com/iliazlobin/sd-distributed-cache-backend-mvp/actions/workflows/lint.yml/badge.svg)](https://github.com/iliazlobin/sd-distributed-cache-backend-mvp/actions/workflows/lint.yml)
[![functional](https://github.com/iliazlobin/sd-distributed-cache-backend-mvp/actions/workflows/functional.yml/badge.svg)](https://github.com/iliazlobin/sd-distributed-cache-backend-mvp/actions/workflows/functional.yml)

HTTP API for a distributed key-value cache backed by Redis. Implements CRC16 hash slot routing (same as Redis Cluster) with a single-node Redis backing store for the MVP.

> **Slug:** `distributed-cache` · **Stack:** Python 3.12 + FastAPI + Redis 7

---

## Quick Start

```bash
# Start the full stack (app + redis)
docker compose up --build

# The API is available at http://localhost:8010
curl http://localhost:8010/healthz
# → {"status":"ok"}
```

To run on a different port:

```bash
APP_PORT=9090 docker compose up --build
```

---

## API

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/healthz` | Health check (200 = alive, Redis reachable) |
| `PUT` | `/cache/{key}` | Store a value with optional TTL |
| `GET` | `/cache/{key}` | Retrieve a value and its remaining TTL |
| `DELETE` | `/cache/{key}` | Delete a key (idempotent) |
| `POST` | `/cache/mget` | Batch retrieve multiple keys |
| `POST` | `/cache/mset` | Batch store multiple key-value pairs |
| `GET` | `/cache/{key}/ttl` | Query remaining TTL (or -1 if no TTL set) |
| `PUT` | `/cache/{key}/ttl` | Extend or shorten a key's TTL |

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

---

## Architecture

The service follows a three-layer architecture:

```
┌─────────────────────────────────────────────┐
│          Routers (HTTP)                      │
│  /cache/{key}  /cache/mget  /cache/mset     │
│  /cache/{key}/ttl  /healthz                 │
└───────────────────┬─────────────────────────┘
                    │
┌───────────────────▼─────────────────────────┐
│          CacheService                        │
│  slot computation → node routing → Redis    │
└───────────────────┬─────────────────────────┘
                    │
┌───────────────────▼─────────────────────────┐
│          SlotService                         │
│  CRC16(key) % 16384 → slot→node lookup      │
└───────────────────┬─────────────────────────┘
                    │
         ┌──────────▼──────────┐
         │   Redis 7           │
         │  In-memory K/V      │
         │  Native TTL via     │
         │  EXPIRE command     │
         └─────────────────────┘
```

**Key routing:** Every key maps to a hash slot via `CRC16(key) % 16384` — the same hash function as Redis Cluster. For the MVP, all slots route to a single Redis instance. Adding nodes is a configuration change, not a code change.

---

## Testing

```bash
# White-box unit tests (no Docker/Redis needed)
pip install -e ".[dev]"
pytest tests/ -v
# → 56 passed in 0.30s

# Black-box acceptance tests (requires running stack)
cd verify
pip install pytest httpx
pytest acceptance/ -v --api-base-url http://localhost:8010
```

### What the 56 unit tests cover

| Suite | Tests | What it tests |
|-------|-------|---------------|
| CRC16 correctness | 4 | XMODEM polynomial against known vectors, reproducibility, all byte values |
| Hash slot computation | 10 | Slot range, determinism, distribution, hash tags (braces, missing braces, empty, multiple pairs) |
| Slot map | 6 | Default single-node, multi-node, out-of-range errors, unowned slots, empty config entries |
| Settings | 3 | Defaults, env overrides, singleton caching |
| Pydantic schemas | 14 | Request/response validation, empty values, zero/negative TTL rejection |
| SlotService | 4 | Key→node resolution, slot computation, key/entry grouping |
| CacheService (mocked) | 15 | SET (with/without TTL), GET (found/missing/no-ttl), DELETE, TTL (get/set), MGET (found/partial), MSET |

---

## CI/CD

Three GitHub Actions workflows:

| Workflow | Trigger | What it does |
|----------|---------|-------------|
| `lint.yml` | PR + every push to `main` + daily | `ruff check` + `ruff format --check` |
| `ci.yml` | PR + every push to `main` + daily | Install deps, run 56 unit tests, build Docker image |
| `functional.yml` | PR + every push to `main` + daily | `docker compose up`, run acceptance tests, `docker compose down` |

---

## Configuration

All configuration is environment-driven via `pydantic-settings`. See `.env.example` for all options.

| Variable | Default | Description |
|----------|---------|-------------|
| `REDIS_HOST` | `redis` | Redis hostname |
| `REDIS_PORT` | `6379` | Redis port |
| `REDIS_DB` | `0` | Redis database index |
| `REDIS_PASSWORD` | `None` | Redis password (set in `.env`, never committed) |
| `REDIS_MAX_CONNECTIONS` | `10` | Connection pool size per node |
| `REDIS_SOCKET_TIMEOUT` | `5.0` | Redis socket timeout (seconds) |
| `CLUSTER_NODES` | `redis-0:redis:6379:leader` | Node config for slot map |
| `CLUSTER_SLOTS` | `0-16383:redis-0` | Slot range ownership |
| `APP_HOST` | `0.0.0.0` | Bind address |
| `APP_PORT` | `8000` | In-container port (override host port via `APP_PORT` env) |

---

## Project Layout

```
├── src/distributed_cache/       # Application code
│   ├── main.py                  # FastAPI app factory + lifespan
│   ├── config.py                # pydantic-settings config
│   ├── redis_client.py          # Async Redis connection pool
│   ├── models/
│   │   └── slot_map.py          # CRC16, SlotMap, NodeConfig
│   ├── schemas/
│   │   ├── cache.py             # Request/response DTOs for cache operations
│   │   └── ttl.py               # Request/response DTOs for TTL operations
│   ├── routers/
│   │   ├── cache.py             # PUT/GET/DELETE /cache/{key}
│   │   ├── multi.py             # POST /cache/mget, /cache/mset
│   │   └── ttl.py               # GET/PUT /cache/{key}/ttl
│   └── services/
│       ├── cache_service.py     # Business logic for all cache operations
│       └── slot_service.py      # Key→slot→node routing
├── tests/                       # White-box unit tests (56 tests)
├── verify/acceptance/           # Black-box acceptance tests (7 files)
├── Dockerfile                   # Multi-stage Docker build (python:3.12-slim)
├── docker-compose.yml           # App + Redis with healthchecks
├── DESIGN.md                    # Architecture decisions, tradeoffs, FR list, data model
├── DEPLOY.md                    # Detailed deployment instructions
└── .env.example                 # All config vars documented
```

---

## Tech Stack

- **Python 3.12** + **FastAPI** — async HTTP framework
- **Redis 7** — in-memory key-value store with native TTL
- **redis[hiredis]** — async Redis client with C parser
- **Uvicorn** — ASGI server
- **pydantic-settings** — env-driven configuration
- **Docker Compose** — local development & deployment
- **pytest** — unit + acceptance testing
- **ruff** — linting and formatting
- **GitHub Actions** — CI/CD (lint, unit tests, functional tests)
