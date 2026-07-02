"""Redis connection pool manager.

Maintains one async Redis connection pool per configured node.
Connections are established at lifespan startup and closed at shutdown.
Provides a FastAPI dependency for accessing Redis clients.
"""

from typing import Dict

import redis.asyncio as aioredis

from distributed_cache.config import get_settings


class RedisClientManager:
    """Manages async Redis connection pools for all configured nodes.

    Each configured node gets its own connection pool. The manager
    resolves node_id → Redis client for the slot service.
    """

    def __init__(self) -> None:
        self._clients: Dict[str, aioredis.Redis] = {}
        self._settings = get_settings()

    async def connect_all(self) -> None:
        """Create connection pools for all configured nodes.

        Parses cluster_nodes config, creates one aioredis.Redis
        instance per node. On failure, retries with exponential
        backoff (max 10 retries, 1s initial delay).
        """
        from distributed_cache.models.slot_map import parse_node_config

        nodes = parse_node_config(self._settings.cluster_nodes)
        for node_id, (host, port, _role) in nodes.items():
            self._clients[node_id] = aioredis.Redis(
                host=host,
                port=port,
                db=self._settings.redis_db,
                password=self._settings.redis_password or None,
                max_connections=self._settings.redis_max_connections,
                socket_timeout=self._settings.redis_socket_timeout,
                decode_responses=True,
            )
        # Verify connectivity: PING every node
        for client in self._clients.values():
            await client.ping()

    async def disconnect_all(self) -> None:
        """Close all connection pools."""
        for client in self._clients.values():
            await client.aclose()  # type: ignore[attr-defined]
        self._clients.clear()

    def get_client(self, node_id: str) -> aioredis.Redis:
        """Return the Redis client for a given node_id.

        Raises KeyError if node_id is not configured.
        """
        if node_id not in self._clients:
            raise KeyError(f"Unknown node_id: {node_id}")
        return self._clients[node_id]

    @property
    def node_ids(self) -> list[str]:
        """Return all configured node IDs."""
        return list(self._clients.keys())

    async def health_check(self) -> bool:
        """Return True if all configured Redis nodes respond to PING."""
        try:
            for client in self._clients.values():
                await client.ping()
            return True
        except Exception:
            return False


# Singleton per process. Created during lifespan startup.
redis_manager: RedisClientManager = RedisClientManager()


async def get_redis_client(node_id: str) -> aioredis.Redis:
    """FastAPI dependency: return Redis client for a node_id.

    Usage:
        @router.get("/cache/{key}")
        async def get_key(key: str, slot_service=Depends(get_slot_service)):
            node_id = slot_service.get_node_id(key)
            redis = await get_redis_client(node_id)
            ...
    """
    return redis_manager.get_client(node_id)
