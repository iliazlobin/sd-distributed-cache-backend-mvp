"""Application configuration — pydantic-settings, env-driven.

All Redis connection parameters and slot map configuration are loaded
from environment variables with sensible local defaults. No hard-coded
hosts or ports.
"""

from functools import lru_cache
from typing import Optional

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings, loaded from environment variables.

    All values have safe local defaults suitable for docker-compose.
    """

    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    # --- Redis connection ---
    redis_host: str = "redis"
    redis_port: int = 6379
    redis_db: int = 0
    redis_password: Optional[str] = None
    redis_max_connections: int = 10
    redis_socket_timeout: float = 5.0

    # --- Slot map ---
    # For MVP, a single Redis node owns all 16384 slots.
    # In production, this is a JSON config or polled from Redis CLUSTER SLOTS.
    # Format: comma-separated "node_id:host:port:role" pairs.
    # Default: single node "redis-0:redis:6379:leader"
    cluster_nodes: str = "redis-0:redis:6379:leader"

    # Slot range ownership. For MVP, one entry: "0-16383:redis-0"
    # Format: comma-separated "start-end:node_id" entries.
    cluster_slots: str = "0-16383:redis-0"

    # --- App ---
    app_host: str = "0.0.0.0"
    app_port: int = 8000


@lru_cache
def get_settings() -> Settings:
    """Return cached Settings instance. Singleton per process."""
    return Settings()
