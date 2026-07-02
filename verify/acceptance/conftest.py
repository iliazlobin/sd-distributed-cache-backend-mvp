"""Shared fixtures and helpers for the Distributed Cache black-box acceptance suite.

These tests do NOT import `src.distributed_cache`. They talk to the
running system via HTTP at API_BASE_URL. Test isolation is achieved
through unique keys per test — no database clearing required.
"""

import os
import uuid

import httpx
import pytest

API_BASE_URL = os.environ.get("API_BASE_URL", "http://localhost:8000")


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(scope="session")
def base_url() -> str:
    return API_BASE_URL


@pytest.fixture(scope="session")
def client(base_url: str) -> httpx.Client:
    """Session-scoped httpx client for the entire acceptance run."""
    with httpx.Client(base_url=base_url, timeout=30) as c:
        yield c


@pytest.fixture
def fresh_key() -> str:
    """Unique cache key per test for isolation."""
    return f"acceptance-{uuid.uuid4().hex[:16]}"


@pytest.fixture
def fresh_value() -> str:
    """Random value string per test."""
    return f"value-{uuid.uuid4().hex[:12]}"


@pytest.fixture
def stored_key(client: httpx.Client, fresh_key: str) -> str:
    """Fixture that creates a key-value pair and returns the key.

    The key has no TTL so it persists across test steps.
    """
    value = f"val-{uuid.uuid4().hex[:8]}"
    r = client.put(f"/cache/{fresh_key}", json={"value": value})
    assert r.status_code == 200
    return fresh_key


@pytest.fixture
def stored_key_with_ttl(client: httpx.Client, fresh_key: str) -> str:
    """Fixture that creates a key-value pair with a 60-second TTL."""
    value = f"val-{uuid.uuid4().hex[:8]}"
    r = client.put(
        f"/cache/{fresh_key}",
        json={"value": value, "ttl_seconds": 60},
    )
    assert r.status_code == 200
    return fresh_key


# ---------------------------------------------------------------------------
# Assertion helpers
# ---------------------------------------------------------------------------


def assert_status(r: httpx.Response, expected_status: int) -> dict:
    """Assert status code and return parsed JSON."""
    assert r.status_code == expected_status, (
        f"Expected {expected_status}, got {r.status_code}: {r.text}"
    )
    return r.json()


def assert_200(r: httpx.Response) -> dict:
    return assert_status(r, 200)


def assert_201(r: httpx.Response) -> dict:
    return assert_status(r, 201)


def assert_400(r: httpx.Response) -> dict:
    body = assert_status(r, 400)
    assert "detail" in body
    return body


def assert_404(r: httpx.Response) -> dict:
    body = assert_status(r, 404)
    assert "detail" in body
    return body


def assert_422(r: httpx.Response) -> dict:
    body = assert_status(r, 422)
    assert "detail" in body
    return body


# ---------------------------------------------------------------------------
# Setup helpers — operate on the running system via HTTP
# ---------------------------------------------------------------------------


def put_key(
    client: httpx.Client,
    key: str,
    value: str,
    ttl_seconds: int | None = None,
) -> dict:
    """PUT a key-value pair. Returns parsed response (200)."""
    body: dict = {"value": value}
    if ttl_seconds is not None:
        body["ttl_seconds"] = ttl_seconds
    r = client.put(f"/cache/{key}", json=body)
    return assert_200(r)


def get_key(client: httpx.Client, key: str) -> dict | None:
    """GET a key. Returns parsed response (200) or None (404)."""
    r = client.get(f"/cache/{key}")
    if r.status_code == 404:
        return None
    return assert_200(r)


def delete_key(client: httpx.Client, key: str) -> dict:
    """DELETE a key. Returns parsed response (200, idempotent)."""
    r = client.delete(f"/cache/{key}")
    return assert_200(r)


def mget_keys(client: httpx.Client, keys: list[str]) -> dict:
    """POST /cache/mget. Returns parsed response (200)."""
    r = client.post("/cache/mget", json={"keys": keys})
    return assert_200(r)


def mset_entries(
    client: httpx.Client,
    entries: list[tuple[str, str, int | None]],
) -> dict:
    """POST /cache/mset. Returns parsed response (200)."""
    body_entries = [
        {"key": k, "value": v, "ttl_seconds": t}
        if t is not None
        else {"key": k, "value": v}
        for k, v, t in entries
    ]
    r = client.post("/cache/mset", json={"entries": body_entries})
    return assert_200(r)


def get_ttl(client: httpx.Client, key: str) -> int | None:
    """GET /cache/{key}/ttl. Returns ttl_seconds (int or -1) or None (404)."""
    r = client.get(f"/cache/{key}/ttl")
    if r.status_code == 404:
        return None
    return assert_200(r)["ttl_seconds"]


def set_ttl(client: httpx.Client, key: str, ttl_seconds: int) -> dict:
    """PUT /cache/{key}/ttl. Returns parsed response (200)."""
    r = client.put(f"/cache/{key}/ttl", json={"ttl_seconds": ttl_seconds})
    return assert_200(r)


def healthz(client: httpx.Client) -> dict:
    """Hit the health check."""
    r = client.get("/healthz")
    return assert_200(r)
