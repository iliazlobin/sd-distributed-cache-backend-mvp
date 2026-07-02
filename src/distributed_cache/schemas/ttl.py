"""Pydantic schemas for TTL query and mutation endpoints."""

from pydantic import BaseModel, Field


class TtlGetResponse(BaseModel):
    """Response for GET /cache/{key}/ttl.

    ttl_seconds:
      positive int: seconds remaining
      -1: key exists but has no TTL
      (404 returned if key does not exist, key returns -2 in Redis)
    """

    key: str
    ttl_seconds: int


class TtlSetRequest(BaseModel):
    """Body for PUT /cache/{key}/ttl."""

    ttl_seconds: int = Field(..., gt=0, description="New TTL in seconds (must be > 0)")


class TtlSetResponse(BaseModel):
    """Response for PUT /cache/{key}/ttl."""

    key: str
    ttl_seconds: int
