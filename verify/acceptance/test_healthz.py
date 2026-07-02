"""Health check — GET /healthz returns 200 with status ok."""


def test_healthz_ok(client):
    """Health check returns 200 and status ok when Redis is reachable."""
    from verify.acceptance.conftest import healthz

    body = healthz(client)
    assert body["status"] == "ok"
