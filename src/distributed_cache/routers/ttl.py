"""TTL query and mutation: GET/PUT /cache/{key}/ttl."""

from fastapi import APIRouter, Depends, HTTPException

from distributed_cache.schemas.ttl import (
    TtlGetResponse,
    TtlSetRequest,
    TtlSetResponse,
)
from distributed_cache.services.cache_service import CacheService, get_cache_service

router = APIRouter(prefix="/cache", tags=["cache"])


@router.get("/{key:path}/ttl", response_model=TtlGetResponse)
async def get_ttl(
    key: str,
    service: CacheService = Depends(get_cache_service),
) -> TtlGetResponse:
    """Query the remaining TTL for a key.

    Response: positive int (seconds remaining), -1 (no TTL set).
    404 if key does not exist.
    """
    ttl = await service.get_ttl(key)
    if ttl == -2:
        raise HTTPException(status_code=404, detail=f"Key '{key}' not found")
    return TtlGetResponse(key=key, ttl_seconds=ttl)


@router.put("/{key:path}/ttl", response_model=TtlSetResponse)
async def set_ttl(
    key: str,
    body: TtlSetRequest,
    service: CacheService = Depends(get_cache_service),
) -> TtlSetResponse:
    """Extend or shorten the TTL for an existing key.

    Body: {"ttl_seconds": 600}. Must be > 0.
    404 if key does not exist.
    """
    success = await service.set_ttl(key, body.ttl_seconds)
    if not success:
        raise HTTPException(status_code=404, detail=f"Key '{key}' not found")
    return TtlSetResponse(key=key, ttl_seconds=body.ttl_seconds)
