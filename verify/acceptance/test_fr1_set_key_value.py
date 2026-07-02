"""FR1: Store a key-value pair with an optional time-to-live.

PUT /cache/{key}
→ 200 with key + status "stored".
Empty value → 400.
Zero/negative TTL → 422.
Overwrite existing key works.
"""

from verify.acceptance.conftest import (
    assert_200,
    assert_400,
    assert_422,
    get_key,
    put_key,
)


def test_put_key_ok(client, fresh_key, fresh_value):
    """Store a key-value pair without TTL returns 200 with key and status."""
    body = put_key(client, fresh_key, fresh_value)
    assert body["key"] == fresh_key
    assert body["status"] == "stored"


def test_put_key_with_ttl(client, fresh_key, fresh_value):
    """Store a key-value pair with TTL returns 200."""
    body = put_key(client, fresh_key, fresh_value, ttl_seconds=300)
    assert body["key"] == fresh_key
    assert body["status"] == "stored"

    # Verify TTL is set
    ttl = get_key(client, fresh_key)
    assert ttl is not None
    assert ttl["ttl_seconds"] is not None
    assert 0 < ttl["ttl_seconds"] <= 300


def test_put_key_empty_value(client, fresh_key):
    """Empty value returns 400."""
    r = client.put(f"/cache/{fresh_key}", json={"value": ""})
    assert_400(r)


def test_put_key_zero_ttl(client, fresh_key, fresh_value):
    """Zero TTL returns 422."""
    r = client.put(
        f"/cache/{fresh_key}",
        json={"value": fresh_value, "ttl_seconds": 0},
    )
    assert_422(r)


def test_put_key_negative_ttl(client, fresh_key, fresh_value):
    """Negative TTL returns 422."""
    r = client.put(
        f"/cache/{fresh_key}",
        json={"value": fresh_value, "ttl_seconds": -5},
    )
    assert_422(r)


def test_put_key_overwrite(client, fresh_key, fresh_value):
    """Overwriting an existing key updates the value."""
    put_key(client, fresh_key, "original")

    # Overwrite with different value
    put_key(client, fresh_key, fresh_value)

    # Verify new value
    result = get_key(client, fresh_key)
    assert result is not None
    assert result["value"] == fresh_value


def test_put_key_overwrite_with_ttl(client, fresh_key, fresh_value):
    """Overwriting with TTL sets the TTL."""
    put_key(client, fresh_key, fresh_value)  # no TTL
    put_key(client, fresh_key, fresh_value, ttl_seconds=60)  # with TTL

    result = get_key(client, fresh_key)
    assert result is not None
    assert result["ttl_seconds"] is not None
    assert result["ttl_seconds"] > 0


def test_put_key_no_ttl(client, fresh_key, fresh_value):
    """Storing without ttl_seconds field sets no TTL."""
    r = client.put(f"/cache/{fresh_key}", json={"value": fresh_value})
    assert_200(r)

    result = get_key(client, fresh_key)
    assert result is not None
    assert result["ttl_seconds"] is None
