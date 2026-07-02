"""Multi-key operations: MGET, MSET.

MGET: POST /cache/mget — fan out to multiple nodes, merge results.
MSET: POST /cache/mset — group by node, pipeline per node.
"""

from fastapi import APIRouter, Depends, HTTPException

from distributed_cache.schemas.cache import (
    MGetRequest,
    MGetResponse,
    MSetRequest,
    MSetResponse,
)
from distributed_cache.services.cache_service import CacheService, get_cache_service

router = APIRouter(prefix="/cache", tags=["cache"])


@router.post("/mget", response_model=MGetResponse)
async def mget_keys(
    body: MGetRequest,
    service: CacheService = Depends(get_cache_service),
) -> MGetResponse:
    """Retrieve multiple keys in one round trip.

    Keys are grouped by owning node, fetched in parallel, and merged.
    Missing keys are absent from the response — no per-key errors.
    """
    if not body.keys:
        raise HTTPException(status_code=400, detail="keys must not be empty")
    results = await service.mget_keys(body.keys)
    return MGetResponse(values=results)


@router.post("/mset", response_model=MSetResponse)
async def mset_entries(
    body: MSetRequest,
    service: CacheService = Depends(get_cache_service),
) -> MSetResponse:
    """Store multiple key-value pairs in one round trip.

    Entries are grouped by owning node and written via Redis pipeline.
    Each entry can have its own optional TTL.
    """
    if not body.entries:
        raise HTTPException(status_code=400, detail="entries must not be empty")
    entries = [(e.key, e.value, e.ttl_seconds) for e in body.entries]
    count = await service.mset_entries(entries)
    return MSetResponse(stored=count)
