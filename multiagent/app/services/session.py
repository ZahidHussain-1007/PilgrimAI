"""Session store: local, file-backed. No external services.

Conversation state is held in memory and mirrored to a small JSON file
(``multiagent/.session_fallback.json``) so history survives uvicorn
restarts. This is deliberately single-process and per-machine.

There is no Redis path: the backend no longer requires (or contacts) a
cache server, which removes the "Redis read failed (TimeoutError ...)"
warning that fired on every cold start.
"""
from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path

from app.core.config import settings


logger = logging.getLogger(__name__)


SESSION_PREFIX = "session:"

# Local store (survives restarts, per-machine).
# PILGRIM_DATA_DIR moves the file onto a persistent disk on platforms whose
# filesystem is wiped on every deploy (Render, Fly, Cloud Run...).
_DATA_DIR = os.environ.get("PILGRIM_DATA_DIR")
FALLBACK_FILE = (
    Path(_DATA_DIR) / "session_fallback.json"
    if _DATA_DIR
    else Path(__file__).resolve().parents[2] / ".session_fallback.json"
)

# key -> (epoch_seconds_expiry, payload_json)
_store: dict[str, tuple[float, str]] = {}
_loaded = False


def _ttl() -> int:
    """Session lifetime; configurable via SESSION_TTL_S (default 24 h)."""
    return int(settings.session_ttl_s)


def _session_key(session_id: str) -> str:
    return f"{SESSION_PREFIX}{session_id}"


def _load() -> None:
    global _loaded
    if _loaded:
        return
    _loaded = True
    try:
        if not FALLBACK_FILE.exists():
            return
        data = json.loads(FALLBACK_FILE.read_text(encoding="utf-8"))
        now = time.time()
        if not isinstance(data, dict):
            return
        for key, item in data.items():
            try:
                expires, payload = item
                if float(expires) > now and isinstance(payload, str):
                    _store[str(key)] = (float(expires), payload)
            except (TypeError, ValueError):
                continue
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("Could not load session store file: %s", exc)


def _persist() -> None:
    try:
        FALLBACK_FILE.write_text(
            json.dumps(
                {k: [exp, payload] for k, (exp, payload) in _store.items()},
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
    except OSError as exc:
        logger.debug("Could not persist session store file: %s", exc)


def _get(key: str) -> str | None:
    _load()
    entry = _store.get(key)
    if entry is None:
        return None
    expires, payload = entry
    if expires <= time.time():
        _store.pop(key, None)
        _persist()
        return None
    return payload


def save_session(
    session_id: str,
    state: dict,
) -> bool:
    key = _session_key(session_id)
    payload = json.dumps(state, ensure_ascii=False)
    _load()
    _store[key] = (time.time() + _ttl(), payload)
    _persist()
    return True


def get_session(
    session_id: str,
) -> dict | None:
    payload = _get(_session_key(session_id))
    if payload is None:
        return None
    try:
        return json.loads(payload)
    except json.JSONDecodeError as exc:
        logger.error("Invalid session data for %s: %s", session_id, exc)
        return None


def delete_session(
    session_id: str,
) -> bool:
    key = _session_key(session_id)
    _load()
    if key in _store:
        _store.pop(key, None)
        _persist()
    return True


def session_exists(
    session_id: str,
) -> bool:
    return _get(_session_key(session_id)) is not None


def touch_session(
    session_id: str,
) -> bool:
    key = _session_key(session_id)
    payload = _get(key)
    if payload is None:
        return False
    _store[key] = (time.time() + _ttl(), payload)
    _persist()
    return True
