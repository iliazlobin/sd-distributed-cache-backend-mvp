# Distributed Cache MVP — Build Spec

## 1. Goal & scope

Build a backend MVP implementing a distributed cache's core primitives: key-value store/retrieve/delete
over HTTP, batched multi-key operations, and TTL management — with Redis Cluster-style CRC16 hash-slot
key routing so the single-node MVP is cluster-ready by configuration. Redis 7 is the sole data store;
expiry is native Redis TTL and eviction is Redis's built-in `maxmemory` policy.

**In scope**
- Single-key store with optional TTL (upsert semantics), retrieve with remaining TTL, idempotent delete
- Batched MGET/MSET with per-node grouping, Redis pipelining, and `asyncio.gather` fan-out
- TTL query and mutation endpoints (`-1` = no expiry; missing key = 404)
- CRC16 (XMODEM) hash-slot computation with `{hash-tag}` support, `% 16384` slot space
- Config-driven slot→node map (`CLUSTER_NODES` / `CLUSTER_SLOTS`) with per-node async connection pools
- Health endpoint verifying Redis reachability (503 when unreachable)
- Docker Compose deployment (app + Redis, both health-checked; Redis not exposed to the host)

**Out of scope**
- Multi-node Redis Cluster provisioning, replication, failover
- MOVED/ASK redirect handling against a live cluster
- Multi-tier caching (in-process L1)
- Custom eviction policies (Redis built-ins used as-is)
- Pub/sub, streams, non-string data structures
- Cache warming / cold-start mitigation
- AuthN/AuthZ (trusted-network MVP)

## 2. Functional requirements

- **FR-1 — Store key-value with optional TTL.** Upsert a string value under a caller-supplied key;
  optional `ttl_seconds` sets native Redis expiry via `SET … EX`.
  `PUT /cache/{key} {value, ttl_seconds?}` → `200 {key, status: "stored"}`; empty value → `400`;
  zero/negative TTL → `422`.
- **FR-2 — Retrieve value + TTL.** Pipeline `GET`+`TTL` in one round trip; return the value and
  remaining TTL (`null` if no expiry).
  `GET /cache/{key}` → `200 {key, value, ttl_seconds}`; missing key → `404`.
- **FR-3 — Delete key (idempotent).** Remove a key and its TTL; deleting a non-existent key is a no-op.
  `DELETE /cache/{key}` → `200 {key, status: "deleted"}` (always, existing or not).
- **FR-4 — Multi-key get/set.** Group keys by owning node, one pipeline per node, fan out concurrently;
  MGET returns only found keys, MSET supports per-entry TTL and returns the stored count.
  `POST /cache/mget {keys}` → `200 {values: {key: {value, ttl_seconds}}}`; empty list → `400`.
  `POST /cache/mset {entries: [{key, value, ttl_seconds?}]}` → `200 {stored}`; empty list → `400`;
  invalid entry → `422`.
- **FR-5 — TTL query and mutation.** Read remaining TTL or set a new one on an existing key.
  `GET /cache/{key}/ttl` → `200 {key, ttl_seconds}` (`-1` = no TTL); missing key → `404`.
  `PUT /cache/{key}/ttl {ttl_seconds}` → `200 {key, ttl_seconds}`; missing key → `404`;
  zero/negative → `422`.
- **HZ — Health check.** `GET /healthz` → `200 {status: "ok"}` when Redis answers `PING`;
  `503 {status: "unhealthy"}` otherwise.

## 3. Stack & deployment

- **Runtime:** Python 3.12, FastAPI, uvicorn
- **Datastore:** Redis 7 (Alpine) — sole data store, no relational database
- **Redis client:** `redis[hiredis]` asyncio client, one connection pool per configured node
- **Configuration:** pydantic-settings (env-driven; `.env` supported, `.env.example` documents all vars)
- **Tests:** pytest — white-box unit tests (mocked Redis) + black-box HTTP acceptance tests
- **Lint:** ruff (check + format), configured in `pyproject.toml`
- **Container:** Docker Compose (app + redis on a private bridge network; Redis port not published;
  app host port set by `APP_PORT`, in-container port 8000)

## 4. Data model

No relational schema — Redis flat key-value space plus an in-memory routing table:

```text
Redis key space (per node)
  key:   caller-supplied string      ← caller owns the namespace; {hash-tag} pins slot
  value: UTF-8 string                ← caller owns serialization
  ttl:   native Redis expiry         ← positive seconds | none (-1) | missing key (-2 → HTTP 404)

SlotMap (in-memory, parsed once at startup)
  NodeConfig { node_id, host, port, role }        ← from CLUSTER_NODES "id:host:port:role,…"
  SlotRange  { start, end, node_id }              ← from CLUSTER_SLOTS "start-end:id,…"
  routing: slot = CRC16(key or hash-tag) % 16384  → owning node_id → connection pool
  MVP default: one node (redis-0) owning slots 0-16383
```

## 5. API

- `PUT /cache/{key}` — store value with optional TTL (upsert)
- `GET /cache/{key}` — retrieve value + remaining TTL
- `DELETE /cache/{key}` — delete key (idempotent)
- `POST /cache/mget` — batch retrieve; only found keys returned
- `POST /cache/mset` — batch store with per-entry optional TTL; returns stored count
- `GET /cache/{key}/ttl` — query remaining TTL (`-1` = no TTL)
- `PUT /cache/{key}/ttl` — extend or shorten TTL on an existing key
- `GET /healthz` — liveness + Redis reachability

Note: the TTL router is mounted before the cache router — both use the `{key:path}` converter, and
mounting cache first would shadow `/cache/{key}/ttl`.

## 6. Test scenarios

- CRC16/slot correctness: XMODEM vectors, determinism, slot ∈ [0, 16383], hash-tag extraction
  (braces, missing braces, empty tag, multiple pairs)
- Slot map: default single node, multi-node configs, out-of-range slot errors, unowned slots
- Store/overwrite: with and without TTL; empty value → 400; zero/negative TTL → 422
- Retrieve: value + TTL returned; TTL decrements over time; special characters in keys; missing → 404
- Delete: key and TTL removed; delete of non-existent key still 200 (idempotent)
- MGET: all found, partial (missing keys absent), empty key list → 400
- MSET: mixed TTLs in one batch, stored count correct, empty entries → 400
- TTL ops: `-1` for no-TTL keys vs 404 for missing keys; extend and shorten take effect
- Health: 200/ok with Redis up (503 path guarded by lifespan ping)
- Validation: pydantic schema rejections surface as 422 with detail

## 7. Module layout

```
src/distributed_cache/
  main.py                 # FastAPI app factory + lifespan (Redis connect/disconnect), /healthz
  config.py               # pydantic-settings (Redis, slot map, app host/port)
  redis_client.py         # RedisClientManager — async pool per node
  models/
    slot_map.py           # CRC16 (XMODEM), key_slot(), NodeConfig, SlotRange, SlotMap
  schemas/
    cache.py              # PUT/GET/DELETE/MGET/MSET request/response DTOs
    ttl.py                # TTL query/mutation DTOs
  routers/
    cache.py              # PUT/GET/DELETE /cache/{key}
    multi.py              # POST /cache/mget, POST /cache/mset (empty-batch 400s)
    ttl.py                # GET/PUT /cache/{key}/ttl (mounted before cache router)
  services/
    cache_service.py      # business logic: slot→node→Redis dispatch, pipelines, fan-out
    slot_service.py       # key→slot→node resolution, key/entry grouping for batches
tests/
  test_distributed_cache.py  # 56 white-box unit tests (mocked Redis; no Docker needed)
verify/
  manifest.env            # UP/READY/ACCEPTANCE/DOWN e2e contract (local + CI)
  acceptance/             # 46 black-box HTTP acceptance tests (one file per FR + healthz)
.github/workflows/        # lint.yml, ci.yml, functional.yml — every push + PR + daily
Dockerfile                # python:3.12-slim image
docker-compose.yml        # app + redis, healthchecks, private network
```

## 8. Run

```bash
cp .env.example .env
APP_PORT=8010 docker compose up --build -d
curl http://localhost:8010/healthz

# white-box unit tests (no Docker needed)
pip install -e ".[dev]" && pytest tests/ -v

# black-box acceptance tests (against the running stack)
API_BASE_URL=http://localhost:8010 python -m pytest verify/acceptance -v
```
