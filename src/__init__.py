"""Distributed Cache — FastAPI service wrapping Redis with CRC16 hash-slot routing.

Architecture:
- Routers: HTTP layer — parse/validate requests, delegate to services.
- Services: business logic — slot computation, Redis command dispatch.
- Models: in-memory data structures — SlotMap, CRC16, hash tags.
- Schemas: Pydantic request/response DTOs.

No database.py — Redis is the sole data store.
"""
