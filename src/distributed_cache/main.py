"""FastAPI application factory and lifespan management.

Exposes create_app() — the app factory pattern. No module-level side
effects. Lifespan connects/disconnects Redis on startup/shutdown.
"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from distributed_cache.redis_client import redis_manager


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Connect Redis on startup, disconnect on shutdown."""
    await redis_manager.connect_all()
    yield
    await redis_manager.disconnect_all()


def create_app() -> FastAPI:
    """Build and return the FastAPI application.

    Mounts all routers and the /healthz endpoint. Uses the
    lifespan context manager for Redis lifecycle management.
    """
    app = FastAPI(
        title="Distributed Cache",
        description="HTTP API for a distributed key-value cache backed by Redis",
        version="0.1.0",
        lifespan=lifespan,
    )

    # /healthz — compose healthcheck + e2e READY probe
    @app.get("/healthz")
    async def healthz() -> dict:
        alive = await redis_manager.health_check()
        if not alive:
            from fastapi.responses import JSONResponse

            return JSONResponse(status_code=503, content={"status": "unhealthy"})
        return {"status": "ok"}

    # Mount routers — TTL must precede cache because cache's /{key:path}
    # would shadow TTL's /{key:path}/ttl (both use :path converter).
    from distributed_cache.routers.cache import router as cache_router
    from distributed_cache.routers.multi import router as multi_router
    from distributed_cache.routers.ttl import router as ttl_router

    app.include_router(ttl_router)
    app.include_router(cache_router)
    app.include_router(multi_router)

    return app
