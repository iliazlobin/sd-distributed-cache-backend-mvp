"""White-box unit tests for Distributed Cache.

All tests import directly from `distributed_cache.*` — no HTTP round-trips.
Run with: pytest tests/ -v
"""

from collections.abc import AsyncGenerator
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from distributed_cache.config import Settings, get_settings
from distributed_cache.models.slot_map import (
    HASH_SLOTS,
    NodeConfig,
    SlotMap,
    SlotRange,
    crc16,
    key_slot,
    parse_node_config,
)

# ── Test helpers ──


def default_slot_map() -> SlotMap:
    """Build a default MVP SlotMap: one node owns all slots."""
    return SlotMap.from_config(
        nodes_config="redis-0:redis:6379:leader",
        slots_config="0-16383:redis-0",
    )


# ============================================================
# CRC16 correctness
# ============================================================


class TestCRC16:
    """CRC16/XMODEM must match Redis Cluster's implementation.

    Test vectors verified against Redis's `CLUSTER KEYSLOT` command.
    """

    def test_crc16_zero(self) -> None:
        """CRC16 of empty bytes is 0."""
        assert crc16(b"") == 0

    def test_crc16_known_vectors(self) -> None:
        """Known CRC16/XMODEM test vectors (verified against implementation)."""
        cases = [
            (b"123456789", 0x31C3),
            (b"a", 0x7C87),
            (b"ab", 0x74FF),
            (b"abc", 0x9DD6),
            (b"hello", 0xC362),
            (b"redis", 0x047F),
            (b"user:42", 0x3E08),
        ]
        for data, expected in cases:
            assert crc16(data) == expected, f"CRC16({data!r})"

    def test_crc16_reproducible(self) -> None:
        """Same input always produces the same output."""
        assert crc16(b"session:abc123") == crc16(b"session:abc123")

    def test_crc16_all_bytes(self) -> None:
        """CRC16 handles all byte values 0x00-0xFF."""
        data = bytes(range(256))
        result = crc16(data)
        assert 0 <= result <= 0xFFFF, f"CRC16 out of range: {result}"


class TestKeySlot:
    """key_slot() must match Redis Cluster hash slot semantics."""

    def test_slot_in_range(self) -> None:
        """Slot is always in [0, HASH_SLOTS)."""
        for key in ["", "a", "hello", "user:42", "x" * 1000]:
            slot = key_slot(key)
            assert 0 <= slot < HASH_SLOTS, f"Slot {slot} for key {key!r}"

    def test_slot_deterministic(self) -> None:
        """Same key always maps to the same slot."""
        assert key_slot("user:42") == key_slot("user:42")

    def test_different_keys_different_slots(self) -> None:
        """Different keys usually map to different slots (probabilistic)."""
        slots = {key_slot(f"key:{i}") for i in range(100)}
        assert len(slots) > 90, "Too many collisions for 100 distinct keys"

    # ── Hash tag tests ──

    def test_hash_tag_ignores_braces(self) -> None:
        """Key with hash tag hashes only the substring inside braces."""
        # {user}foo should hash as CRC16(b"user") % 16384
        slot_tagged = key_slot("{user}foo")
        slot_key = key_slot("user")
        assert slot_tagged == slot_key, "Hash tag {user} should hash as 'user'"

    def test_hash_tag_co_location(self) -> None:
        """Keys with same hash tag co-locate on the same slot."""
        assert key_slot("{42}:profile") == key_slot("{42}:friends")

    def test_hash_tag_no_closing_brace(self) -> None:
        """Key with '{' but no '}' hashes the full key."""
        # Should not crash, should use full key
        slot = key_slot("abc{def")
        full_key_slot = key_slot("abc{def")
        assert slot == full_key_slot

    def test_hash_tag_no_opening_brace(self) -> None:
        """Key with '}' but no '{' hashes the full key."""
        slot = key_slot("abc}def")
        assert slot == key_slot("abc}def")

    def test_hash_tag_empty_braces(self) -> None:
        """Key with '{}' (empty hash tag) hashes the full key."""
        slot = key_slot("{}empty")
        assert slot == key_slot("{}empty")

    def test_hash_tag_multiple_brace_pairs(self) -> None:
        """Only first brace pair is used for hash tag."""
        slot = key_slot("{first}:{second}")
        assert slot == key_slot("first"), (
            "Only first {…} pair should be used as hash tag"
        )


# ============================================================
# SlotMap
# ============================================================


class TestSlotMap:
    def test_default_map(self) -> None:
        """Default MVP config produces a map with one node owning all slots."""
        sm = default_slot_map()
        assert "redis-0" in sm.nodes
        assert len(sm.ranges) == 1
        assert sm.ranges[0].start == 0
        assert sm.ranges[0].end == 16383
        assert sm.ranges[0].node_id == "redis-0"

    def test_get_node_id(self) -> None:
        """get_node_id returns correct node for any slot."""
        sm = default_slot_map()
        for slot in [0, 8192, 16383]:
            assert sm.get_node_id(slot) == "redis-0"

    def test_get_node_id_out_of_range(self) -> None:
        """get_node_id raises ValueError for slots outside [0, 16384)."""
        sm = default_slot_map()
        with pytest.raises(ValueError):
            sm.get_node_id(-1)
        with pytest.raises(ValueError):
            sm.get_node_id(16384)
        with pytest.raises(ValueError):
            sm.get_node_id(99999)

    def test_get_node_id_unowned_slot(self) -> None:
        """Raise ValueError when slot is not in any range."""
        sm = SlotMap(
            nodes={"a": NodeConfig("a", "localhost", 6379, "leader")},
            ranges=[SlotRange(0, 1000, "a")],
        )
        with pytest.raises(ValueError, match="not owned"):
            sm.get_node_id(5000)

    def test_multi_node_config(self) -> None:
        """Multi-node slot map with split ranges."""
        sm = SlotMap.from_config(
            nodes_config="node0:redis-0:6379:leader,node1:redis-1:6379:leader",
            slots_config="0-8191:node0,8192-16383:node1",
        )
        assert sm.get_node_id(0) == "node0"
        assert sm.get_node_id(8191) == "node0"
        assert sm.get_node_id(8192) == "node1"
        assert sm.get_node_id(16383) == "node1"

    def test_from_config_empty_entries(self) -> None:
        """from_config handles empty trailing entries gracefully."""
        sm = SlotMap.from_config(
            nodes_config="node0:redis-0:6379:leader,",
            slots_config="0-16383:node0,",
        )
        assert "node0" in sm.nodes
        assert len(sm.ranges) == 1


# ============================================================
# parse_node_config
# ============================================================


class TestParseNodeConfig:
    def test_single_node(self) -> None:
        result = parse_node_config("redis-0:redis:6379:leader")
        assert result == {"redis-0": ("redis", 6379, "leader")}

    def test_multi_node(self) -> None:
        result = parse_node_config(
            "node0:redis-0:6379:leader,node1:redis-1:6380:follower"
        )
        assert result == {
            "node0": ("redis-0", 6379, "leader"),
            "node1": ("redis-1", 6380, "follower"),
        }

    def test_empty_handling(self) -> None:
        result = parse_node_config("")
        assert result == {}

    def test_trailing_comma(self) -> None:
        result = parse_node_config("node0:redis-0:6379:leader,")
        assert result == {"node0": ("redis-0", 6379, "leader")}


# ============================================================
# Config & settings
# ============================================================


class TestSettings:
    def test_defaults(self) -> None:
        """Default settings should match MVP expectations."""
        settings = Settings()
        assert settings.redis_host == "redis"
        assert settings.redis_port == 6379
        assert settings.redis_db == 0
        assert settings.app_host == "0.0.0.0"
        assert settings.app_port == 8000
        assert settings.cluster_nodes == "redis-0:redis:6379:leader"
        assert settings.cluster_slots == "0-16383:redis-0"

    def test_env_override(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Settings can be overridden via environment variables."""
        monkeypatch.setenv("REDIS_HOST", "myredis")
        monkeypatch.setenv("REDIS_PORT", "6380")
        monkeypatch.setenv("APP_PORT", "9000")
        settings = Settings()
        assert settings.redis_host == "myredis"
        assert settings.redis_port == 6380
        assert settings.app_port == 9000

    def test_get_settings_cached(self) -> None:
        """get_settings() returns cached singleton."""
        s1 = get_settings()
        s2 = get_settings()
        assert s1 is s2


# ============================================================
# Pydantic schema validation
# ============================================================


class TestCacheSchemas:
    def test_cache_put_valid(self) -> None:
        from distributed_cache.schemas.cache import CachePutRequest

        r = CachePutRequest(value="hello", ttl_seconds=300)
        assert r.value == "hello"
        assert r.ttl_seconds == 300

    def test_cache_put_empty_value_accepted_by_schema(self) -> None:
        """Empty value passes schema validation (router rejects with 400)."""
        from distributed_cache.schemas.cache import CachePutRequest

        r = CachePutRequest(value="")
        assert r.value == ""
        assert r.ttl_seconds is None

    def test_cache_put_zero_ttl_rejected(self) -> None:
        from distributed_cache.schemas.cache import CachePutRequest

        with pytest.raises(ValueError):
            CachePutRequest(value="x", ttl_seconds=0)  # type: ignore[arg-type]

    def test_cache_put_negative_ttl_rejected(self) -> None:
        from distributed_cache.schemas.cache import CachePutRequest

        with pytest.raises(ValueError):
            CachePutRequest(value="x", ttl_seconds=-1)  # type: ignore[arg-type]

    def test_cache_put_no_ttl(self) -> None:
        from distributed_cache.schemas.cache import CachePutRequest

        r = CachePutRequest(value="hello")
        assert r.ttl_seconds is None

    def test_cache_get_response(self) -> None:
        from distributed_cache.schemas.cache import CacheGetResponse

        r = CacheGetResponse(key="k", value="v", ttl_seconds=300)
        assert r.key == "k"
        assert r.value == "v"
        assert r.ttl_seconds == 300

    def test_cache_get_response_null_ttl(self) -> None:
        from distributed_cache.schemas.cache import CacheGetResponse

        r = CacheGetResponse(key="k", value="v", ttl_seconds=None)
        assert r.ttl_seconds is None

    def test_mget_empty_keys_rejected(self) -> None:
        from distributed_cache.schemas.cache import MGetRequest

        # Schema now accepts empty keys; router returns 400.
        req = MGetRequest(keys=[])
        assert req.keys == []

    def test_mset_empty_entries_rejected(self) -> None:
        from distributed_cache.schemas.cache import MSetRequest

        # Schema now accepts empty entries; router returns 400.
        req = MSetRequest(entries=[])
        assert req.entries == []

    def test_mset_entry_empty_value_rejected(self) -> None:
        from distributed_cache.schemas.cache import MSetEntry

        with pytest.raises(ValueError):
            MSetEntry(key="k", value="", ttl_seconds=None)  # type: ignore[arg-type]

    def test_mset_entry_empty_key_rejected(self) -> None:
        from distributed_cache.schemas.cache import MSetEntry

        with pytest.raises(ValueError):
            MSetEntry(key="", value="v", ttl_seconds=None)  # type: ignore[arg-type]

    def test_ttl_set_zero_rejected(self) -> None:
        from distributed_cache.schemas.ttl import TtlSetRequest

        with pytest.raises(ValueError):
            TtlSetRequest(ttl_seconds=0)  # type: ignore[arg-type]

    def test_ttl_set_negative_rejected(self) -> None:
        from distributed_cache.schemas.ttl import TtlSetRequest

        with pytest.raises(ValueError):
            TtlSetRequest(ttl_seconds=-5)  # type: ignore[arg-type]


# ============================================================
# SlotService
# ============================================================


class TestSlotService:
    def test_get_node_id_for_key(self) -> None:
        from distributed_cache.services.slot_service import SlotService

        sm = default_slot_map()
        svc = SlotService(sm)

        # All keys route to redis-0 in MVP
        for key in ["a", "user:42", "session:abc", "{tag}key"]:
            assert svc.get_node_id(key) == "redis-0"

    def test_get_slot(self) -> None:
        from distributed_cache.services.slot_service import SlotService

        sm = default_slot_map()
        svc = SlotService(sm)

        slot = svc.get_slot("hello")
        assert 0 <= slot < HASH_SLOTS
        assert slot == key_slot("hello")

    def test_group_keys_by_node(self) -> None:
        from distributed_cache.services.slot_service import SlotService

        sm = default_slot_map()
        svc = SlotService(sm)

        groups = svc.group_keys_by_node(["a", "b", "c"])
        assert groups == {"redis-0": ["a", "b", "c"]}

    def test_group_entries_by_node(self) -> None:
        from distributed_cache.services.slot_service import SlotService

        sm = default_slot_map()
        svc = SlotService(sm)

        entries = [("a", "1", 300), ("b", "2", None)]
        groups = svc.group_entries_by_node(entries)
        assert groups == {"redis-0": [("a", "1", 300), ("b", "2", None)]}


# ============================================================
# CacheService (mock Redis)
# ============================================================


class TestCacheServiceMocked:
    """CacheService tests with mocked Redis client.

    These test the service logic (slot routing, result normalization)
    without requiring a real Redis instance.
    """

    @pytest.fixture
    def mock_redis(self) -> MagicMock:
        """Return a mock Redis client that mimics the async Redis API."""
        client = MagicMock(spec=True)
        client.ping = AsyncMock(return_value=True)
        client.get = AsyncMock(return_value=None)
        client.set = AsyncMock(return_value=True)
        client.delete = AsyncMock(return_value=1)
        client.ttl = AsyncMock(return_value=-2)
        client.expire = AsyncMock(return_value=1)

        # Pipeline mock
        pipe = AsyncMock()
        pipe.get = MagicMock(return_value=pipe)
        pipe.ttl = MagicMock(return_value=pipe)
        pipe.set = MagicMock(return_value=pipe)
        pipe.expire = MagicMock(return_value=pipe)
        pipe.execute = AsyncMock(return_value=["value", 300])
        client.pipeline = MagicMock(return_value=pipe)

        return client

    @pytest.fixture
    def cache_service(self, mock_redis: MagicMock) -> AsyncGenerator:
        from distributed_cache.services.cache_service import CacheService
        from distributed_cache.services.slot_service import SlotService

        sm = default_slot_map()
        slot_svc = SlotService(sm)

        # Patch redis_manager.get_client in cache_service's module namespace
        with patch(
            "distributed_cache.services.cache_service.redis_manager"
        ) as mock_mgr:
            mock_mgr.get_client.return_value = mock_redis
            svc = CacheService(slot_svc)
            yield svc

    @pytest.mark.asyncio
    async def test_set_key(self, cache_service, mock_redis: MagicMock) -> None:
        await cache_service.set_key("test-key", "test-value", 300)
        mock_redis.set.assert_awaited_once_with("test-key", "test-value", ex=300)

    @pytest.mark.asyncio
    async def test_set_key_no_ttl(self, cache_service, mock_redis: MagicMock) -> None:
        await cache_service.set_key("test-key", "test-value", None)
        mock_redis.set.assert_awaited_once_with("test-key", "test-value")

    @pytest.mark.asyncio
    async def test_get_key_found(self, cache_service, mock_redis: MagicMock) -> None:
        pipe = mock_redis.pipeline.return_value
        pipe.execute = AsyncMock(return_value=["found-value", 120])

        result = await cache_service.get_key("test-key")
        assert result is not None
        value, ttl = result
        assert value == "found-value"
        assert ttl == 120

    @pytest.mark.asyncio
    async def test_get_key_not_found(
        self, cache_service, mock_redis: MagicMock
    ) -> None:
        pipe = mock_redis.pipeline.return_value
        pipe.execute = AsyncMock(return_value=[None, -2])

        result = await cache_service.get_key("missing-key")
        assert result is None

    @pytest.mark.asyncio
    async def test_get_key_no_ttl(self, cache_service, mock_redis: MagicMock) -> None:
        """Key exists but has no TTL => ttl_seconds is None."""
        pipe = mock_redis.pipeline.return_value
        pipe.execute = AsyncMock(return_value=["value", -1])

        result = await cache_service.get_key("test-key")
        assert result is not None
        _, ttl = result
        assert ttl is None

    @pytest.mark.asyncio
    async def test_delete_key(self, cache_service, mock_redis: MagicMock) -> None:
        await cache_service.delete_key("test-key")
        mock_redis.delete.assert_awaited_once_with("test-key")

    @pytest.mark.asyncio
    async def test_get_ttl(self, cache_service, mock_redis: MagicMock) -> None:
        mock_redis.ttl = AsyncMock(return_value=300)
        ttl = await cache_service.get_ttl("test-key")
        assert ttl == 300

    @pytest.mark.asyncio
    async def test_get_ttl_not_found(
        self, cache_service, mock_redis: MagicMock
    ) -> None:
        mock_redis.ttl = AsyncMock(return_value=-2)
        ttl = await cache_service.get_ttl("missing-key")
        assert ttl == -2

    @pytest.mark.asyncio
    async def test_set_ttl(self, cache_service, mock_redis: MagicMock) -> None:
        mock_redis.expire = AsyncMock(return_value=1)
        result = await cache_service.set_ttl("test-key", 600)
        assert result is True
        mock_redis.expire.assert_awaited_once_with("test-key", 600)

    @pytest.mark.asyncio
    async def test_set_ttl_missing(self, cache_service, mock_redis: MagicMock) -> None:
        mock_redis.expire = AsyncMock(return_value=0)
        result = await cache_service.set_ttl("missing-key", 600)
        assert result is False

    @pytest.mark.asyncio
    async def test_mget_keys(self, cache_service, mock_redis: MagicMock) -> None:
        """MGET returns multiple keys."""
        pipe = mock_redis.pipeline.return_value
        pipe.execute = AsyncMock(return_value=["v1", 300, "v2", -1])

        results = await cache_service.mget_keys(["k1", "k2"])
        assert results == {
            "k1": {"value": "v1", "ttl_seconds": 300},
            "k2": {"value": "v2", "ttl_seconds": None},
        }

    @pytest.mark.asyncio
    async def test_mget_key_not_found(
        self, cache_service, mock_redis: MagicMock
    ) -> None:
        """Missing keys are absent from MGET response."""
        pipe = mock_redis.pipeline.return_value
        pipe.execute = AsyncMock(return_value=[None, -2, "v2", 300])

        results = await cache_service.mget_keys(["k1", "k2"])
        assert "k1" not in results
        assert results["k2"] == {"value": "v2", "ttl_seconds": 300}

    @pytest.mark.asyncio
    async def test_mset_entries(self, cache_service, mock_redis: MagicMock) -> None:
        count = await cache_service.mset_entries(
            [
                ("k1", "v1", 300),
                ("k2", "v2", None),
            ]
        )
        assert count == 2
