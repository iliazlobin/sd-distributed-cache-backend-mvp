"""In-memory data structures: SlotMap, CRC16 hash, hash tag extraction.

This module implements the core routing logic matched to Redis Cluster's
hash slot computation. Every key maps to a slot (0..16383); every slot
maps to a node. The SlotService in services/ wraps this for the router layer.
"""

from dataclasses import dataclass, field
from typing import Dict, List, Tuple


# --- CRC16 (XMODEM variant) — matches Redis Cluster's hash function ---

_CRC16_TABLE: List[int] = []


def _init_crc16_table() -> None:
    """Precompute CRC16 lookup table for polynomial 0x1021 (XMODEM)."""
    global _CRC16_TABLE
    if _CRC16_TABLE:
        return
    for i in range(256):
        crc = i << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = (crc << 1) ^ 0x1021
            else:
                crc <<= 1
        _CRC16_TABLE.append(crc & 0xFFFF)


def crc16(data: bytes) -> int:
    """Compute CRC16/XMODEM checksum of `data`.

    Polynomial: 0x1021, initial value: 0x0000, no XOR-out.
    This matches Redis Cluster's key-to-slot hash function.
    """
    _init_crc16_table()
    crc = 0x0000
    for byte in data:
        idx = ((crc >> 8) ^ byte) & 0xFF
        crc = ((crc << 8) ^ _CRC16_TABLE[idx]) & 0xFFFF
    return crc


HASH_SLOTS = 16384


def key_slot(key: str) -> int:
    """Compute the Redis Cluster hash slot for a key.

    If the key contains '{...}', only the substring between the first '{'
    and the first '}' is hashed (hash tag). Otherwise the full key is hashed.

    Examples:
        key_slot("user:42")           → CRC16(b"user:42") % 16384
        key_slot("user:{42}:profile") → CRC16(b"42") % 16384
        key_slot("abc{def")           → CRC16(b"abc{def") % 16384  (no closing brace)
        key_slot("abc}def")           → CRC16(b"abc}def") % 16384  (no opening brace)
        key_slot("{}empty")           → CRC16(b"{}empty") % 16384  (empty content uses full key)
    """
    key_bytes = key.encode("utf-8")

    # Hash tag extraction: find first '{' and first '}' after it
    left = key.find("{")
    if left != -1:
        right = key.find("}", left + 1)
        if right != -1 and right > left + 1:  # non-empty hash tag
            key_bytes = key[left + 1 : right].encode("utf-8")

    return crc16(key_bytes) % HASH_SLOTS


# --- Slot map data structures ---


@dataclass
class NodeConfig:
    """Configuration for a single Redis node in the cluster."""

    node_id: str
    host: str
    port: int
    role: str  # "leader" or "follower"


@dataclass
class SlotRange:
    """A contiguous range of hash slots owned by a single node."""

    start: int  # inclusive
    end: int  # inclusive
    node_id: str


@dataclass
class SlotMap:
    """In-memory mapping of hash slots to Redis nodes.

    Initialized from config at startup. For MVP, a single node owns
    all 16384 slots. The lookup is O(log N) via binary search over
    sorted slot ranges.
    """

    nodes: Dict[str, NodeConfig] = field(default_factory=dict)
    ranges: List[SlotRange] = field(default_factory=list)

    def get_node_id(self, slot: int) -> str:
        """Return the node_id that owns the given slot.

        Raises ValueError if slot is out of range or unowned.
        Uses binary search over sorted, non-overlapping ranges.
        """
        if not (0 <= slot < HASH_SLOTS):
            raise ValueError(f"Slot {slot} out of range [0, {HASH_SLOTS})")

        lo, hi = 0, len(self.ranges) - 1
        while lo <= hi:
            mid = (lo + hi) // 2
            r = self.ranges[mid]
            if slot < r.start:
                hi = mid - 1
            elif slot > r.end:
                lo = mid + 1
            else:
                return r.node_id

        raise ValueError(f"Slot {slot} is not owned by any node")

    @classmethod
    def from_config(cls, nodes_config: str, slots_config: str) -> "SlotMap":
        """Parse config strings and build a SlotMap.

        nodes_config: "node_id:host:port:role,..."
        slots_config: "start-end:node_id,..."
        """
        nodes: Dict[str, NodeConfig] = {}
        for entry in nodes_config.split(","):
            entry = entry.strip()
            if not entry:
                continue
            node_id, host, port, role = entry.split(":")
            nodes[node_id] = NodeConfig(
                node_id=node_id, host=host, port=int(port), role=role
            )

        ranges: List[SlotRange] = []
        for entry in slots_config.split(","):
            entry = entry.strip()
            if not entry:
                continue
            range_part, node_id = entry.split(":")
            start_str, end_str = range_part.split("-")
            ranges.append(
                SlotRange(start=int(start_str), end=int(end_str), node_id=node_id)
            )

        ranges.sort(key=lambda r: r.start)
        return cls(nodes=nodes, ranges=ranges)


def parse_node_config(nodes_config: str) -> Dict[str, Tuple[str, int, str]]:
    """Parse cluster_nodes config into a dict of node_id → (host, port, role).

    Utility used by redis_client.py to initialize connection pools.
    """
    result: Dict[str, Tuple[str, int, str]] = {}
    for entry in nodes_config.split(","):
        entry = entry.strip()
        if not entry:
            continue
        parts = entry.split(":")
        node_id, host, port_str, role = parts[0], parts[1], parts[2], parts[3]
        result[node_id] = (host, int(port_str), role)
    return result
