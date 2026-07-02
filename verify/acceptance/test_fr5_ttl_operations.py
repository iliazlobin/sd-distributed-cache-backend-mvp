"""FR5: Query or extend a key's remaining time-to-live.

GET /cache/{key}/ttl
→ 200 with ttl_seconds (positive int or -1).
Missing key → 404.

PUT /cache/{key}/ttl
→ 200 with key + new ttl_seconds.
Missing key → 404.
Zero/negative ttl_seconds → 422.
"""

import time


from verify.acceptance.conftest import (
    assert_404,
    assert_422,
    get_key,
    get_ttl,
    put_key,
    set_ttl,
)


# ── GET TTL ──


def test_get_ttl_with_ttl(client, stored_key_with_ttl):
    """GET /ttl returns positive seconds for key with TTL."""
    ttl = get_ttl(client, stored_key_with_ttl)
    assert ttl is not None
    assert ttl > 0


def test_get_ttl_without_ttl(client, stored_key):
    """GET /ttl returns -1 for key without TTL."""
    ttl = get_ttl(client, stored_key)
    assert ttl == -1


def test_get_ttl_not_found(client, fresh_key):
    """GET /ttl returns 404 for non-existent key."""
    assert get_ttl(client, fresh_key) is None


def test_get_ttl_decrements(client, fresh_key):
    """TTL decreases over time."""
    put_key(client, fresh_key, "test", ttl_seconds=60)
    t1 = get_ttl(client, fresh_key)
    time.sleep(2)
    t2 = get_ttl(client, fresh_key)
    assert t2 is not None and t1 is not None
    assert t2 <= t1


# ── SET TTL ──


def test_set_ttl_on_existing(client, stored_key):
    """PUT /ttl extends TTL on existing key."""
    body = set_ttl(client, stored_key, 120)
    assert body["key"] == stored_key
    assert body["ttl_seconds"] == 120

    ttl = get_ttl(client, stored_key)
    assert ttl is not None
    assert ttl > 0  # no longer -1; TTL was set


def test_set_ttl_extend(client, stored_key_with_ttl):
    """PUT /ttl with larger value extends TTL."""
    set_ttl(client, stored_key_with_ttl, 600)
    ttl = get_ttl(client, stored_key_with_ttl)
    assert ttl is not None
    assert 0 < ttl <= 600


def test_set_ttl_shorten(client, stored_key_with_ttl):
    """PUT /ttl with smaller value shortens TTL."""
    set_ttl(client, stored_key_with_ttl, 5)
    ttl = get_ttl(client, stored_key_with_ttl)
    assert ttl is not None
    assert ttl <= 5


def test_set_ttl_not_found(client, fresh_key):
    """PUT /ttl on missing key returns 404."""
    r = client.put(f"/cache/{fresh_key}/ttl", json={"ttl_seconds": 60})
    assert_404(r)


def test_set_ttl_zero(client, stored_key):
    """PUT /ttl with 0 returns 422."""
    r = client.put(f"/cache/{stored_key}/ttl", json={"ttl_seconds": 0})
    assert_422(r)


def test_set_ttl_negative(client, stored_key):
    """PUT /ttl with negative value returns 422."""
    r = client.put(f"/cache/{stored_key}/ttl", json={"ttl_seconds": -10})
    assert_422(r)


def test_set_ttl_then_get_key_reflects_ttl(client, fresh_key):
    """After setting TTL, GET /cache/{key} shows the TTL."""
    put_key(client, fresh_key, "no-ttl-yet")  # no TTL
    set_ttl(client, fresh_key, 300)
    result = get_key(client, fresh_key)
    assert result["ttl_seconds"] is not None
    assert result["ttl_seconds"] > 0
