"""FR4: Retrieve or update multiple keys in one round trip.

POST /cache/mget
→ 200 with found keys map. Missing keys absent. Empty array → 400.

POST /cache/mset
→ 200 with count of stored keys. Mixed TTLs work. Empty array → 400.
"""

from verify.acceptance.conftest import (
    assert_400,
    assert_422,
    get_key,
    mget_keys,
    mset_entries,
    put_key,
)


# ── MGET ──


def test_mget_all_found(client, fresh_key):
    """MGET returns all keys when all exist."""
    k1, k2, k3 = f"{fresh_key}-a", f"{fresh_key}-b", f"{fresh_key}-c"
    put_key(client, k1, "val1")
    put_key(client, k2, "val2")
    put_key(client, k3, "val3")

    result = mget_keys(client, [k1, k2, k3])
    assert len(result["values"]) == 3
    assert result["values"][k1]["value"] == "val1"
    assert result["values"][k2]["value"] == "val2"
    assert result["values"][k3]["value"] == "val3"


def test_mget_partial_found(client, fresh_key):
    """MGET returns only found keys; missing keys are absent."""
    k1, k2 = f"{fresh_key}-a", f"{fresh_key}-b"
    put_key(client, k1, "val1")

    result = mget_keys(client, [k1, k2])
    assert k1 in result["values"]
    assert k2 not in result["values"]
    assert len(result["values"]) == 1


def test_mget_none_found(client, fresh_key):
    """MGET with no existing keys returns empty map."""
    result = mget_keys(client, [fresh_key])
    assert result["values"] == {}


def test_mget_empty_keys_array(client):
    """MGET with empty keys array returns 400."""
    r = client.post("/cache/mget", json={"keys": []})
    assert_400(r)


def test_mget_empty_string_key(client):
    """MGET with empty string key returns 422."""
    r = client.post("/cache/mget", json={"keys": ["valid", ""]})
    assert_422(r)


def test_mget_with_ttls(client, fresh_key):
    """MGET includes TTLs for keys that have them."""
    k1, k2 = f"{fresh_key}-a", f"{fresh_key}-b"
    put_key(client, k1, "val1", ttl_seconds=60)
    put_key(client, k2, "val2")  # no TTL

    result = mget_keys(client, [k1, k2])
    assert result["values"][k1]["ttl_seconds"] is not None
    assert result["values"][k2]["ttl_seconds"] is None


def test_mget_single_key(client, fresh_key):
    """MGET with a single key works."""
    put_key(client, fresh_key, "solo")
    result = mget_keys(client, [fresh_key])
    assert result["values"][fresh_key]["value"] == "solo"


# ── MSET ──


def test_mset_multiple_keys(client, fresh_key):
    """MSET stores multiple keys and returns count."""
    k1, k2 = f"{fresh_key}-a", f"{fresh_key}-b"
    result = mset_entries(
        client,
        [
            (k1, "val1", None),
            (k2, "val2", None),
        ],
    )
    assert result["stored"] == 2

    # Verify both stored
    assert get_key(client, k1)["value"] == "val1"
    assert get_key(client, k2)["value"] == "val2"


def test_mset_with_mixed_ttls(client, fresh_key):
    """MSET with some TTLs and some without."""
    k1, k2 = f"{fresh_key}-a", f"{fresh_key}-b"
    mset_entries(
        client,
        [
            (k1, "val1", 60),
            (k2, "val2", None),
        ],
    )

    assert get_key(client, k1)["ttl_seconds"] is not None
    assert get_key(client, k2)["ttl_seconds"] is None


def test_mset_empty_entries(client):
    """MSET with empty entries array returns 400."""
    r = client.post("/cache/mset", json={"entries": []})
    assert_400(r)


def test_mset_empty_key(client, fresh_key):
    """MSET with empty string key returns 422."""
    r = client.post(
        "/cache/mset",
        json={"entries": [{"key": "", "value": "x"}]},
    )
    assert_422(r)


def test_mset_empty_value(client, fresh_key):
    """MSET with empty value returns 422."""
    r = client.post(
        "/cache/mset",
        json={"entries": [{"key": fresh_key, "value": ""}]},
    )
    assert_422(r)


def test_mset_single_entry(client, fresh_key):
    """MSET with a single entry works."""
    result = mset_entries(client, [(fresh_key, "solo", None)])
    assert result["stored"] == 1
