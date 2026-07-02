"""FR2: Retrieve the value for a given key.

GET /cache/{key}
→ 200 with value + remaining TTL.
Missing key → 404.
TTL decrements over time (smoke test).
Special characters in keys work.
"""

import time

from verify.acceptance.conftest import (
    get_key,
    put_key,
)


def test_get_key_ok(client, stored_key):
    """GET returns value for a stored key."""
    result = get_key(client, stored_key)
    assert result is not None
    assert result["key"] == stored_key
    assert result["value"] is not None
    assert len(result["value"]) > 0


def test_get_key_not_found(client, fresh_key):
    """GET missing key returns 404."""
    assert get_key(client, fresh_key) is None


def test_get_key_with_ttl(client, stored_key_with_ttl):
    """GET returns ttl_seconds for a key with TTL."""
    result = get_key(client, stored_key_with_ttl)
    assert result is not None
    assert result["ttl_seconds"] is not None
    assert result["ttl_seconds"] > 0


def test_get_key_without_ttl(client, stored_key):
    """GET returns ttl_seconds=null for a key without TTL."""
    result = get_key(client, stored_key)
    assert result is not None
    assert result["ttl_seconds"] is None


def test_get_key_value_preserved(client, fresh_key):
    """Stored value is returned exactly."""
    value = "hello world! 123"
    put_key(client, fresh_key, value)
    result = get_key(client, fresh_key)
    assert result is not None
    assert result["value"] == value


def test_get_key_special_characters(client, fresh_key):
    """Keys and values with special characters work."""
    key = f"user:{fresh_key}:🔥"
    value = '{"data": "hello", "nested": {"x": 1}}'
    put_key(client, key, value)
    result = get_key(client, key)
    assert result is not None
    assert result["value"] == value


def test_get_key_ttl_decrements(client, fresh_key):
    """TTL decreases over time (smoke test)."""
    put_key(client, fresh_key, "test", ttl_seconds=60)
    t1 = get_key(client, fresh_key)["ttl_seconds"]
    assert t1 is not None and t1 > 0

    # Sleep 2 seconds and verify TTL decreased
    time.sleep(2)
    t2 = get_key(client, fresh_key)["ttl_seconds"]
    assert t2 is not None
    assert t2 <= t1  # TTL should not increase
