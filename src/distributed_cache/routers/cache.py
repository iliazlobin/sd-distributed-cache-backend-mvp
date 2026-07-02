"""Single-key cache operations: PUT, GET, DELETE /cache/{key}.

Routers are thin — parse HTTP, validate, delegate to CacheService,
serialize response. No Redis commands here.
"""

from fastapi import APIRouter, Depends, HTTPException

from distributed_cache.schemas.cache import (
    CachePutRequest,
    CachePutResponse,
    CacheGetResponse,
    CacheDeleteResponse,
)
from distributed_cache.services.cache_service import CacheService, get_cache_service

router = APIRouter(prefix="/cache", tags=["cache"])


@router.put("/{key:path}", response_model=CachePutResponse, status_code=200)
async def put_key(
    key: str,
    body: CachePutRequest,
    service: CacheService = Depends(get_cache_service),
) -> CachePutResponse:
    """Store a key-value pair with optional TTL. Upsert semantics."""
    if not body.value:
        raise HTTPException(status_code=400, detail="Value must not be empty")
    await service.set_key(key, body.value, body.ttl_seconds)
    return CachePutResponse(key=key, status="stored")


@router.get("/{key:path}", response_model=CacheGetResponse)
async def get_key(
    key: str,
    service: CacheService = Depends(get_cache_service),
) -> CacheGetResponse:
    """Retrieve a value and its remaining TTL. 404 if absent."""
    result = await service.get_key(key)
    if result is None:
        raise HTTPException(status_code=404, detail=f"Key '{key}' not found")
    value, ttl = result
    return CacheGetResponse(
        key=key,
        value=value,
        ttl_seconds=ttl,
    )


@router.delete("/{key:path}", response_model=CacheDeleteResponse)
async def delete_key(
    key: str,
    service: CacheService = Depends(get_cache_service),
) -> CacheDeleteResponse:
    """Delete a key. Idempotent — always returns 200."""
    await service.delete_key(key)
    return CacheDeleteResponse(key=key, status="deleted")
