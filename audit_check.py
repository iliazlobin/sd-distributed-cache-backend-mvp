"""Quick audit: verify Pydantic schemas raise correct HTTP status codes."""

import sys

sys.path.insert(0, "src")

from distributed_cache.schemas.cache import CachePutRequest

# Test 1: Empty value → should be 400 (not 422)
# With min_length=1, Pydantic raises ValidationError → FastAPI returns 422
from pydantic import ValidationError

try:
    CachePutRequest(value="")
    print("ERROR: Empty value NOT rejected!")
except ValidationError as e:
    print(f"Empty value rejected with ValidationError ({len(e.errors())} errors):")
    for err in e.errors():
        print(f"  - loc={err['loc']}, msg={err['msg']}, type={err['type']}")
    print("Note: FastAPI will convert this to 422, but acceptance test expects 400")

try:
    CachePutRequest(value="hello", ttl_seconds=0)
    print("ERROR: Zero TTL NOT rejected!")
except ValidationError as e:
    print(f"\nZero TTL rejected with ValidationError: {e.errors()[0]['msg']}")
    print("Note: FastAPI returns 422 — this matches acceptance test expectation")

try:
    CachePutRequest(value="hello", ttl_seconds=-5)
    print("ERROR: Negative TTL NOT rejected!")
except ValidationError as e:
    print(f"Negative TTL rejected: {e.errors()[0]['msg']}")
    print("Note: FastAPI returns 422 — matches")
