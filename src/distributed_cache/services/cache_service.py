"""Cache service — business logic for all cache operations.

Composes SlotService (routing) with RedisClientManager (I/O).
Every method:
  1. Computes the target slot/node via SlotService.
  2. Dispatches the corresponding Redis command.
  3. Normalizes Redis results to API response shapes.
"""

import asyncio
import logging
from typing import Optional


from distributed_cache.redis_client import redis_manager
from distributed_cache.services.slot_service import SlotService, get_slot_service

logger = logging.getLogger(__name__)


class CacheService:
    """Cache operations: SET, GET, DEL, MGET, MSET, TTL, EXPIRE.

    All methods are async. Redis command dispatch uses the connection
    pool for the resolved node. Multi-key operations fan out to
    multiple nodes with asyncio.gather.
    """

    def __init__(self, slot_service: SlotService) -> None:
        self._slots = slot_service

    # ── single-key operations ──

    async def set_key(self, key: str, value: str, ttl_seconds: int | None) -> None:
        """Store a key-value pair with optional TTL. Upsert semantics."""
        node_id = self._slots.get_node_id(key)
        redis = redis_manager.get_client(node_id)
        if ttl_seconds is not None:
            await redis.set(key, value, ex=ttl_seconds)
        else:
            await redis.set(key, value)

    async def get_key(self, key: str) -> Optional[tuple[str, Optional[int]]]:
        """Retrieve value and TTL for a key.

        Returns (value, ttl_seconds) or None if key not found.
        ttl_seconds is None if key has no TTL.
        """
        node_id = self._slots.get_node_id(key)
        redis = redis_manager.get_client(node_id)

        # Pipeline GET + TTL for one round-trip
        pipe = redis.pipeline()
        pipe.get(key)
        pipe.ttl(key)
        results = await pipe.execute()
        value, ttl = results

        if value is None:
            return None
        # Redis TTL: -1 = no TTL, -2 = not found (shouldn't happen if value exists)
        return (value, None if ttl == -1 else ttl)

    async def delete_key(self, key: str) -> None:
        """Delete a key. Silent no-op if key doesn't exist."""
        node_id = self._slots.get_node_id(key)
        redis = redis_manager.get_client(node_id)
        await redis.delete(key)

    # ── multi-key operations ──

    async def mget_keys(self, keys: list[str]) -> dict[str, dict]:
        """Retrieve multiple keys. Fan out by node, merge results.

        Returns: {key: {"value": "...", "ttl_seconds": <int|null>}, ...}
        Only found keys appear.
        """
        groups = self._slots.group_keys_by_node(keys)

        async def fetch_node(node_id: str, node_keys: list[str]) -> dict[str, dict]:
            redis = redis_manager.get_client(node_id)
            pipe = redis.pipeline()
            for k in node_keys:
                pipe.get(k)
                pipe.ttl(k)
            raw = await pipe.execute()

            result = {}
            for i, k in enumerate(node_keys):
                value = raw[i * 2]
                ttl = raw[i * 2 + 1]
                if value is not None:
                    result[k] = {
                        "value": value,
                        "ttl_seconds": None if ttl == -1 else ttl,
                    }
            return result

        # Fan out to all nodes in parallel
        tasks = [
            fetch_node(node_id, node_keys) for node_id, node_keys in groups.items()
        ]
        partials = await asyncio.gather(*tasks)

        # Merge all partial results
        merged: dict[str, dict] = {}
        for partial in partials:
            merged.update(partial)
        return merged

    async def mset_entries(self, entries: list[tuple[str, str, int | None]]) -> int:
        """Store multiple key-value pairs. Fan out by node, pipeline per node.

        Returns: total number of keys stored.
        """
        groups = self._slots.group_entries_by_node(entries)

        async def store_node(
            node_id: str, node_entries: list[tuple[str, str, int | None]]
        ) -> int:
            redis = redis_manager.get_client(node_id)
            pipe = redis.pipeline()

            # First: MSET all values (MSET can't set TTLs inline)
            for key, value, _ttl in node_entries:
                pipe.set(key, value)

            # Then: EXPIRE for entries with TTLs
            for key, _value, ttl in node_entries:
                if ttl is not None:
                    pipe.expire(key, ttl)

            await pipe.execute()
            return len(node_entries)

        tasks = [
            store_node(node_id, node_entries)
            for node_id, node_entries in groups.items()
        ]
        counts = await asyncio.gather(*tasks)
        return sum(counts)

    # ── TTL operations ──

    async def get_ttl(self, key: str) -> int:
        """Query the remaining TTL for a key.

        Returns:
            positive int: seconds remaining
            -1: key exists but has no TTL
            -2: key does not exist
        """
        node_id = self._slots.get_node_id(key)
        redis = redis_manager.get_client(node_id)
        return await redis.ttl(key)

    async def set_ttl(self, key: str, ttl_seconds: int) -> bool:
        """Set or update the TTL for an existing key.

        Returns True if the key exists and TTL was set, False if key absent.
        """
        node_id = self._slots.get_node_id(key)
        redis = redis_manager.get_client(node_id)
        result = await redis.expire(key, ttl_seconds)
        return bool(result)


# Singleton — initialized with the global SlotService
_cache_service: CacheService | None = None


def get_cache_service() -> CacheService:
    """FastAPI dependency: return the singleton CacheService."""
    global _cache_service
    if _cache_service is None:
        _cache_service = CacheService(get_slot_service())
    return _cache_service
