"""Session store: local file-backed, no external services.

Covers round-trip save/get, delete, exists/touch, TTL expiry, and reload
from the JSON file (simulated restart). There is no Redis path to test:
the backend no longer contacts a cache server.
"""
from __future__ import annotations

import json
import time

import pytest

from app.services import session as session_mod


@pytest.fixture()
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(session_mod, "FALLBACK_FILE", tmp_path / "sessions.json")
    monkeypatch.setattr(session_mod, "_store", {})
    monkeypatch.setattr(session_mod, "_loaded", False)
    return session_mod


def test_save_and_get_roundtrip(store):
    assert store.save_session("s1", {"history": [{"user": "hi"}]}) is True
    state = store.get_session("s1")
    assert state == {"history": [{"user": "hi"}]}


def test_delete_removes_session(store):
    store.save_session("s1", {"history": []})
    assert store.delete_session("s1") is True
    assert store.get_session("s1") is None


def test_exists_and_touch(store):
    assert store.session_exists("s1") is False
    store.save_session("s1", {"history": []})
    assert store.session_exists("s1") is True
    assert store.touch_session("s1") is True
    assert store.touch_session("missing") is False


def test_expired_entry_is_dropped(store):
    key = store._session_key("old")
    store._store[key] = (time.time() - 1, '{"history": []}')
    store._persist()
    assert store.get_session("old") is None
    assert key not in store._store


def test_reload_from_file_after_restart(store):
    store.save_session("s1", {"history": [{"user": "yo"}]})
    # simulate process restart: memory empty, file remains
    store._store.clear()
    store._loaded = False
    assert store.get_session("s1") == {"history": [{"user": "yo"}]}


def test_file_is_json_with_expiry(store):
    store.save_session("s1", {"history": []})
    raw = store.FALLBACK_FILE.read_text(encoding="utf-8")
    assert '"session:s1"' in raw
    data = json.loads(raw)
    entry = data["session:s1"]
    assert isinstance(entry, list) and len(entry) == 2
    assert float(entry[0]) > time.time()  # expiry is in the future


def test_ttl_comes_from_settings(store, monkeypatch):
    """SESSION_TTL_S drives expiry instead of a hardcoded constant."""
    from app.core.config import settings

    monkeypatch.setattr(settings, "session_ttl_s", 60)
    before = time.time()
    store.save_session("s1", {"history": []})
    expires, _payload = store._store["session:s1"]
    assert before + 55 < expires <= before + 65
