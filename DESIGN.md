# Distributed Cache — Design

A distributed key-value cache MVP exposed as an HTTP API and backed by Redis. The service
implements Redis Cluster-style consistent key partitioning — `CRC16(key) % 16384` hash slots
mapped to nodes through a configurable slot map — on top of a single Redis 7 node. Callers get
single-key CRUD, batched multi-key get/set with per-node pipeline fan-out, and full TTL
management (set-on-write, query, extend/shorten) with expiry enforced natively by Redis.
Eviction under memory pressure is delegated to Redis's built-in `maxmemory` policies rather
than reimplemented in the service layer.

- **Stack:** Python 3.12 · FastAPI · Uvicorn · Redis 7 (Alpine) · `redis[hiredis]` async client · pydantic-settings · Docker Compose
- **Repo:** [iliazlobin/sd-distributed-cache-backend-mvp](https://github.com/iliazlobin/sd-distributed-cache-backend-mvp)

## Architecture

Three layers inside one FastAPI process, with Redis as the sole data store:

```
┌─────────────────────────────────────────────┐
│          Routers (HTTP)                     │
│  /cache/{key}   /cache/mget   /cache/mset   │
│  /cache/{key}/ttl   /healthz                │
└───────────────────┬─────────────────────────┘
                    │ validated DTOs (pydantic)
┌───────────────────▼─────────────────────────┐
│          CacheService                       │
│  slot computation → node routing →          │
│  Redis command dispatch (pipelines,         │
│  asyncio.gather fan-out for mget/mset)      │
└───────────────────┬─────────────────────────┘
                    │
┌───────────────────▼─────────────────────────┐
│          SlotService + SlotMap              │
│  CRC16(key) % 16384 → slot→node lookup      │
│  (hash-tag aware: {…} substring hashing)    │
└───────────────────┬─────────────────────────┘
                    │ per-node connection pools
         ┌──────────▼──────────┐
         │   Redis 7           │
         │  in-memory K/V      │
         │  native TTL (EXPIRE)│
         │  built-in eviction  │
         └─────────────────────┘
```

- **Routers** (`src/distributed_cache/routers/`) parse and validate requests, call the service,
  and map service results to HTTP status codes (404 for missing keys, 400 for empty
  values/batches, 422 for schema violations). No Redis commands live here.
- **CacheService** (`services/cache_service.py`) owns the business logic: it resolves each key
  to a node via SlotService, then dispatches Redis commands. Single-key GET pipelines
  `GET`+`TTL` into one round trip; MGET/MSET group keys by owning node and fan out with
  `asyncio.gather`, one pipeline per node.
- **SlotService / SlotMap** (`services/slot_service.py`, `models/slot_map.py`) implement the
  CRC16 (XMODEM) hash function and the slot→node mapping, both parsed once at startup from
  `CLUSTER_NODES` / `CLUSTER_SLOTS` config. Hash tags (`{…}`) are honored so callers can pin
  related keys to the same slot.
- **RedisClientManager** (`redis_client.py`) keeps one async connection pool per configured
  node; pools are opened in the FastAPI lifespan at startup and closed at shutdown.

## Key design decisions

1. **CRC16 hash-slot routing, not a bespoke hash ring.** Keys map to one of 16384 slots via
   `CRC16(key) % 16384` — the exact scheme Redis Cluster uses, including `{hash-tag}`
   extraction. This keeps the routing layer compatible with a future real cluster and makes
   key placement deterministic and testable against known vectors.
2. **Single Redis node for the MVP, cluster-ready by configuration.** All 16384 slots are
   owned by one node (`CLUSTER_SLOTS=0-16383:redis-0`). Adding nodes is a config change
   (`CLUSTER_NODES`/`CLUSTER_SLOTS`), not a code change — the fan-out, grouping, and per-node
   pooling paths already exercise the multi-node code shape.
3. **Redis is the sole data store.** No relational database; the cache is the system of record
   for cached entries, and callers own durability of their source data.
4. **Native Redis TTL, built-in eviction.** Expiry uses `SET … EX` / `EXPIRE` / `TTL` rather
   than an application-level sweeper; eviction under memory pressure is Redis's `maxmemory`
   policy, deliberately out of the service layer.
5. **Pipeline fan-out for batch operations.** MGET/MSET group keys by owning node, issue one
   Redis pipeline per node, and run node fetches concurrently with `asyncio.gather` — one
   network round trip per node regardless of batch size.
6. **String-only values; callers own serialization.** The API stores and returns opaque
   strings, keeping the cache schema-free.
7. **Router mount order is intentional.** The TTL router is mounted before the cache router
   because both use the `{key:path}` converter — mounting cache first would shadow
   `GET/PUT /cache/{key}/ttl`.
8. **Env-driven configuration with process-lifetime singletons.** All settings come from
   pydantic-settings (`.env` / environment); SlotService and CacheService are initialized once
   per process from that config.

## Data model / storage layout

There is no relational schema. All cached data lives in Redis as flat key-value pairs:

- **Keys** — raw caller-supplied strings (the caller owns the key namespace). Keys may contain
  `/` and special characters; `{…}` hash tags control slot placement.
- **Values** — UTF-8 strings only; callers serialize/deserialize their own payloads.
- **TTL** — tracked natively by Redis per key. API convention: positive integer = seconds
  remaining, `null`/`-1` = key exists with no expiry, missing key = HTTP 404 (Redis `-2`).
- **Slot map** — in-memory, built at startup from two env vars:
  - `CLUSTER_NODES` = `node_id:host:port:role,…` (default `redis-0:redis:6379:leader`)
  - `CLUSTER_SLOTS` = `start-end:node_id,…` (default `0-16383:redis-0`)

## API summary

| Method | Path | Description | Errors |
|--------|------|-------------|--------|
| `GET` | `/healthz` | Health check; verifies Redis reachability | 503 unhealthy |
| `PUT` | `/cache/{key}` | Store a value with optional `ttl_seconds` (upsert) | 400 empty value, 422 non-positive TTL |
| `GET` | `/cache/{key}` | Retrieve value + remaining TTL | 404 missing key |
| `DELETE` | `/cache/{key}` | Delete a key (idempotent — 200 even if absent) | — |
| `POST` | `/cache/mget` | Batch retrieve; only found keys appear in the response | 400 empty key list |
| `POST` | `/cache/mset` | Batch store; per-entry optional TTL; returns stored count | 400 empty entries, 422 invalid entry |
| `GET` | `/cache/{key}/ttl` | Query remaining TTL (`-1` = no TTL) | 404 missing key |
| `PUT` | `/cache/{key}/ttl` | Extend or shorten a key's TTL | 404 missing key, 422 non-positive TTL |

## Functional requirements ↔ acceptance tests

Each functional requirement is verified by a dedicated black-box acceptance suite in
`verify/acceptance/`, run over HTTP against the fully deployed Docker Compose stack
(46 tests total):

| FR | Requirement | Endpoint(s) | Acceptance suite | Tests |
|----|-------------|-------------|------------------|-------|
| FR1 | Store a key-value pair with optional TTL | `PUT /cache/{key}` | `verify/acceptance/test_fr1_set_key_value.py` | 8 |
| FR2 | Retrieve the value + remaining TTL for a key | `GET /cache/{key}` | `verify/acceptance/test_fr2_get_key_value.py` | 7 |
| FR3 | Delete a key explicitly before expiry (idempotent) | `DELETE /cache/{key}` | `verify/acceptance/test_fr3_delete_key.py` | 6 |
| FR4 | Retrieve or update multiple keys in one round trip | `POST /cache/mget`, `POST /cache/mset` | `verify/acceptance/test_fr4_multi_get_set.py` | 13 |
| FR5 | Query or extend a key's remaining time-to-live | `GET /cache/{key}/ttl`, `PUT /cache/{key}/ttl` | `verify/acceptance/test_fr5_ttl_operations.py` | 11 |
| HZ | Health check reflects Redis reachability | `GET /healthz` | `verify/acceptance/test_healthz.py` | 1 |

## Test scenarios

Two independent test layers cover the system:

**White-box unit tests — `tests/test_distributed_cache.py` (56 tests, no Docker/Redis needed):**

| Suite | Tests | What it verifies |
|-------|-------|------------------|
| CRC16 correctness | 4 | XMODEM polynomial against known vectors, reproducibility, all byte values |
| Hash slot computation | 10 | Slot range, determinism, distribution, hash tags (braces, missing braces, empty, multiple pairs) |
| Slot map | 6 | Default single-node, multi-node, out-of-range errors, unowned slots, empty config entries |
| Settings | 3 | Defaults, env overrides, singleton caching |
| Pydantic schemas | 14 | Request/response validation, empty values, zero/negative TTL rejection |
| SlotService | 4 | Key→node resolution, slot computation, key/entry grouping |
| CacheService (mocked Redis) | 15 | SET with/without TTL, GET found/missing/no-TTL, DELETE, TTL get/set, MGET found/partial, MSET |

**Black-box acceptance tests — `verify/acceptance/` (46 tests, HTTP against the running stack):**

- Store/overwrite with and without TTL; empty value rejected (400); non-positive TTL rejected (422)
- Retrieve returns value + TTL; TTL visibly decrements over time; special characters in keys; missing key → 404
- Delete removes the key and its TTL; deleting a non-existent key still returns 200 (idempotence)
- MGET returns only found keys, partial results for mixed batches, 400 on empty key list
- MSET stores mixed-TTL batches atomically per node, returns stored count, 400 on empty entries
- TTL query distinguishes "no TTL" (`-1`) from "missing key" (404); TTL extend and shorten take effect
- Health endpoint returns `{"status": "ok"}` when Redis is reachable

The `verify/manifest.env` contract defines the UP / READY / ACCEPTANCE / DOWN lifecycle used to
run the acceptance suite identically on a local machine and in CI.

## Test results

Three GitHub Actions workflows run the full suite on every push + daily (plus every pull
request):

| Workflow | What it runs | Live results |
|----------|--------------|--------------|
| [![ci](https://github.com/iliazlobin/sd-distributed-cache-backend-mvp/actions/workflows/ci.yml/badge.svg)](https://github.com/iliazlobin/sd-distributed-cache-backend-mvp/actions/workflows/ci.yml) | 56 white-box unit tests + Docker image build | [ci workflow runs](https://github.com/iliazlobin/sd-distributed-cache-backend-mvp/actions/workflows/ci.yml) |
| [![lint](https://github.com/iliazlobin/sd-distributed-cache-backend-mvp/actions/workflows/lint.yml/badge.svg)](https://github.com/iliazlobin/sd-distributed-cache-backend-mvp/actions/workflows/lint.yml) | `ruff check` + `ruff format --check` over `src/`, `tests/`, `verify/` | [lint workflow runs](https://github.com/iliazlobin/sd-distributed-cache-backend-mvp/actions/workflows/lint.yml) |
| [![functional](https://github.com/iliazlobin/sd-distributed-cache-backend-mvp/actions/workflows/functional.yml/badge.svg)](https://github.com/iliazlobin/sd-distributed-cache-backend-mvp/actions/workflows/functional.yml) | Full stack via `docker compose up`, 46 black-box acceptance tests, teardown | [functional workflow runs](https://github.com/iliazlobin/sd-distributed-cache-backend-mvp/actions/workflows/functional.yml) |

## Out of scope (MVP)

- Multi-node Redis Cluster deployment (the slot map and fan-out paths are ready; provisioning is not)
- Async replication and failover
- Multi-tier caching (in-process L1)
- Custom eviction policies (Redis `maxmemory` built-ins are used as-is)
- Pub/sub, streams, and non-string data structures
- Cache warming / cold-start mitigation
