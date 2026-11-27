from __future__ import annotations

import json
import logging
import time
from typing import Any

from app.core.config import settings

logger = logging.getLogger(__name__)

TRAVEL_CACHE_PREFIX = "travel:v2:"

# In-process TTL cache: key -> (epoch_seconds_expiry, payload_dict)
_store: dict[str, tuple[float, dict[str, Any]]] = {}


def _normalize_part(value: Any) -> str:
    return str(value).strip().lower().replace(" ", "_")


def _cache_key(kind: str, *parts: Any) -> str:
    normalized = ":".join(_normalize_part(part) for part in parts)
    return f"{TRAVEL_CACHE_PREFIX}{kind}:{normalized}"


def _ttl_for_kind(kind: str) -> int:
    ttl_map = {
        "geocode": settings.ttl_geocode_s,
        "route": settings.ttl_route_s,
        "places": settings.ttl_places_s,
    }
    return ttl_map.get(kind, settings.ttl_route_s)


def _prune() -> None:
    """Drop expired entries so a long-lived process does not leak."""
    now = time.time()
    for key in [k for k, (exp, _) in _store.items() if exp <= now]:
        _store.pop(key, None)


def get_fact(kind: str, *parts: Any) -> dict[str, Any] | None:
    key = _cache_key(kind, *parts)

    entry = _store.get(key)
    if entry is None:
        return None

    expires, payload = entry
    if expires <= time.time():
        _store.pop(key, None)
        return None

    if not isinstance(payload, dict):
        logger.warning("Invalid travel cache payload: %s", key)
        return None

    if payload.get("negative") is True:
        return None

    return payload


def set_fact(
    kind: str,
    *parts: Any,
    payload: dict[str, Any],
    ttl: int | None = None,
) -> bool:
    if payload.get("status") == "FAILED":
        return set_negative(
            kind,
            *parts,
            error={
                "status": "FAILED",
                "reason": payload.get("metadata", {}).get("reason"),
            },
        )

    cache_ttl = ttl if ttl is not None else _ttl_for_kind(kind)
    key = _cache_key(kind, *parts)

    _prune()
    # Round-trip through JSON so callers never mutate the cached object.
    _store[key] = (
        time.time() + cache_ttl,
        json.loads(json.dumps(payload, ensure_ascii=False, default=str)),
    )
    return True


def set_negative(
    kind: str,
    *parts: Any,
    error: dict[str, Any],
) -> bool:
    key = _cache_key(kind, *parts)

    _prune()
    _store[key] = (
        time.time() + settings.ttl_negative_s,
        {"negative": True, "error": error},
    )
    return True
