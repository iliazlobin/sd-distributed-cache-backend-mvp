"""FR3: Delete a key explicitly before its TTL expires.

DELETE /cache/{key}
→ 200 with key + status "deleted".
Idempotent — deleting non-existent key returns 200.
After delete, GET returns 404.
TTL is also cleared on delete.
"""

from verify.acceptance.conftest import (
    delete_key,
    get_key,
    get_ttl,
    put_key,
)


def test_delete_existing_key(client, stored_key):
    """DELETE removes a stored key."""
    body = delete_key(client, stored_key)
    assert body["key"] == stored_key
    assert body["status"] == "deleted"

    # Key should no longer exist
    assert get_key(client, stored_key) is None


def test_delete_nonexistent_key(client, fresh_key):
    """DELETE on non-existent key returns 200 (idempotent)."""
    body = delete_key(client, fresh_key)
    assert body["key"] == fresh_key
    assert body["status"] == "deleted"


def test_delete_idempotent(client, stored_key):
    """Deleting the same key twice returns 200 both times."""
    delete_key(client, stored_key)  # first delete
    delete_key(client, stored_key)  # second delete — still 200


def test_delete_then_get_404(client, stored_key):
    """After delete, GET returns 404."""
    delete_key(client, stored_key)
    assert get_key(client, stored_key) is None


def test_delete_clears_ttl(client, stored_key_with_ttl):
    """After delete, TTL query returns 404."""
    delete_key(client, stored_key_with_ttl)
    assert get_ttl(client, stored_key_with_ttl) is None


def test_delete_multiple_independent(client, fresh_key):
    """Deleting key A does not affect key B."""
    key_a = f"{fresh_key}-a"
    key_b = f"{fresh_key}-b"
    put_key(client, key_a, "value-a")
    put_key(client, key_b, "value-b")

    delete_key(client, key_a)

    # key_a gone
    assert get_key(client, key_a) is None
    # key_b still there
    result = get_key(client, key_b)
    assert result is not None
    assert result["value"] == "value-b"
