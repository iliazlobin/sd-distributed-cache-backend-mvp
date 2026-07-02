"""Slot resolution service — key → slot → node routing.

Wraps the SlotMap and CRC16 functions from models/slot_map.py
into a service that the CacheService composes. Handles MOVED/ASK
errors from Redis (cluster-aware, though MVP has one node).
"""

import logging

from distributed_cache.config import get_settings
from distributed_cache.models.slot_map import SlotMap, key_slot

logger = logging.getLogger(__name__)


class SlotService:
    """Resolves keys to Redis node IDs using the slot map.

    Initialized once from config at startup. The slot map is static
    for MVP (single node). In production, it would be periodically
    refreshed from CLUSTER SLOTS or gossip.
    """

    def __init__(self, slot_map: SlotMap) -> None:
        self._slot_map = slot_map

    def get_node_id(self, key: str) -> str:
        """Compute the hash slot for `key` and return the owning node_id.

        Raises ValueError if the slot is not owned by any node.
        """
        slot = key_slot(key)
        return self._slot_map.get_node_id(slot)

    def get_slot(self, key: str) -> int:
        """Return the hash slot for `key` (0..16383)."""
        return key_slot(key)

    def group_keys_by_node(self, keys: list[str]) -> dict[str, list[str]]:
        """Group keys by their owning node_id.

        Returns: {node_id: [key1, key2, ...]}
        Used by CacheService for MGET/MSET fan-out.
        """
        groups: dict[str, list[str]] = {}
        for key in keys:
            node_id = self.get_node_id(key)
            groups.setdefault(node_id, []).append(key)
        return groups

    def group_entries_by_node(
        self, entries: list[tuple[str, str, int | None]]
    ) -> dict[str, list[tuple[str, str, int | None]]]:
        """Group (key, value, ttl) entries by their owning node_id.

        Used by CacheService for MSET fan-out.
        """
        groups: dict[str, list[tuple[str, str, int | None]]] = {}
        for key, value, ttl in entries:
            node_id = self.get_node_id(key)
            groups.setdefault(node_id, []).append((key, value, ttl))
        return groups


# Singleton — initialized once from config
_slot_service: SlotService | None = None


def get_slot_service() -> SlotService:
    """Return the singleton SlotService, initializing if needed."""
    global _slot_service
    if _slot_service is None:
        settings = get_settings()
        slot_map = SlotMap.from_config(settings.cluster_nodes, settings.cluster_slots)
        _slot_service = SlotService(slot_map)
    return _slot_service
