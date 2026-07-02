"""Pydantic schemas for cache CRUD operations.

All request/response DTOs for PUT, GET, DELETE, MGET, MSET endpoints.
Values are strings — the caller owns serialization.
"""

from typing import Dict, List, Optional

from pydantic import BaseModel, Field, field_validator


# --- Single-key operations ---


class CachePutRequest(BaseModel):
    """Body for PUT /cache/{key}."""

    value: str = Field(
        ..., description="Value to store (non-empty; validated by router as 400)"
    )
    ttl_seconds: Optional[int] = Field(
        default=None, gt=0, description="TTL in seconds; null/absent = no expiry"
    )


class CachePutResponse(BaseModel):
    """Response for PUT /cache/{key}."""

    key: str
    status: str = "stored"


class CacheGetResponse(BaseModel):
    """Response for GET /cache/{key}."""

    key: str
    value: str
    ttl_seconds: Optional[int] = Field(
        default=None, description="Remaining TTL seconds; null = no TTL set"
    )


class CacheDeleteResponse(BaseModel):
    """Response for DELETE /cache/{key}. Always 200, idempotent."""

    key: str
    status: str = "deleted"


# --- Multi-key operations ---


class MGetRequest(BaseModel):
    """Body for POST /cache/mget."""

    keys: List[str] = Field(..., min_length=1, description="Keys to retrieve")

    # Validate no empty strings in keys
    @field_validator("keys")
    @classmethod
    def validate_keys_not_empty(cls, v: List[str]) -> List[str]:
        for key in v:
            if not key.strip():
                raise ValueError("Keys must not be empty strings")
        return v


class KeyValueEntry(BaseModel):
    """A single entry in an MGET response."""

    value: str
    ttl_seconds: Optional[int] = None


class MGetResponse(BaseModel):
    """Response for POST /cache/mget. Only found keys appear."""

    values: Dict[str, KeyValueEntry]


class MSetEntry(BaseModel):
    """A single entry in an MSET request."""

    key: str = Field(..., min_length=1)
    value: str = Field(..., min_length=1)
    ttl_seconds: Optional[int] = Field(default=None, gt=0)


class MSetRequest(BaseModel):
    """Body for POST /cache/mset."""

    entries: List[MSetEntry] = Field(..., min_length=1)


class MSetResponse(BaseModel):
    """Response for POST /cache/mset."""

    stored: int = Field(..., description="Number of keys stored")
