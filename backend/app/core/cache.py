"""Shared fail-open Redis client, JSON cache helpers, and Pub/Sub event broker.

When REDIS_ENABLED is False, REDIS_URL is unset, TESTING is active, or Redis is
unreachable, all cache operations fail open cleanly and Pub/Sub falls back to an
in-process asyncio queue fan-out broker.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import threading
import time
from collections import defaultdict
from typing import Any

from app.core.config import CACHE_DEFAULT_TTL_SECONDS, REDIS_URL
from app.core.observability import record_cache_op

logger = logging.getLogger("markethub.cache")

_client_lock = threading.Lock()
_redis_client: Any = None
_last_warn_ts: float = 0.0
_WARN_THROTTLE_SECONDS = 30.0

# In-process async Pub/Sub fallback: channel -> set of (loop, asyncio.Queue)
_inproc_lock = threading.Lock()
_inproc_subscribers: dict[str, set[tuple[asyncio.AbstractEventLoop, asyncio.Queue[str]]]] = defaultdict(set)


def _log_redis_warning(op: str, exc: Exception) -> None:
    global _last_warn_ts
    now = time.monotonic()
    if now - _last_warn_ts >= _WARN_THROTTLE_SECONDS:
        _last_warn_ts = now
        logger.warning("Redis %s failed (failing open): %s", op, exc)


def is_redis_configured() -> bool:
    """Return True if Redis is configured and enabled outside TESTING."""
    if os.getenv("TESTING"):
        return False
    url = os.getenv("REDIS_URL", REDIS_URL).strip()
    if not url:
        return False
    enabled_raw = os.getenv("REDIS_ENABLED", "true").lower()
    return enabled_raw in ("true", "1", "yes")


def get_redis_client() -> Any | None:
    """Return a lazily initialized singleton Redis client, or None if disabled/unavailable."""
    global _redis_client
    if not is_redis_configured():
        return None
    if _redis_client is not None:
        return _redis_client
    with _client_lock:
        if _redis_client is not None:
            return _redis_client
        try:
            import redis

            url = os.getenv("REDIS_URL", REDIS_URL).strip()
            _redis_client = redis.Redis.from_url(
                url,
                decode_responses=True,
                socket_connect_timeout=1.5,
                socket_timeout=1.5,
                retry_on_timeout=False,
                health_check_interval=30,
            )
            return _redis_client
        except Exception as exc:
            _log_redis_warning("init", exc)
            return None


def close_redis_client() -> None:
    """Close and reset the singleton Redis client."""
    global _redis_client
    with _client_lock:
        if _redis_client is not None:
            try:
                _redis_client.close()
            except Exception as exc:
                logger.debug("Error closing Redis client: %s", exc)
            _redis_client = None


def is_redis_available() -> bool:
    """Ping Redis with short timeout; return True only if reachable."""
    client = get_redis_client()
    if client is None:
        return False
    try:
        return bool(client.ping())
    except Exception as exc:
        _log_redis_warning("ping", exc)
        return False


def cache_get_json(key: str) -> Any | None:
    """Fetch and JSON-decode a cached value; returns None on miss or Redis error."""
    client = get_redis_client()
    if client is None:
        return None
    try:
        raw = client.get(key)
        if raw is None:
            record_cache_op("miss")
            return None
        record_cache_op("hit")
        return json.loads(raw)
    except Exception as exc:
        record_cache_op("error")
        _log_redis_warning(f"get({key})", exc)
        return None


def cache_set_json(key: str, value: Any, ttl_seconds: int | None = None) -> bool:
    """JSON-encode and store a value in Redis with TTL; fails open on error."""
    client = get_redis_client()
    if client is None:
        return False
    ttl = CACHE_DEFAULT_TTL_SECONDS if ttl_seconds is None else max(1, int(ttl_seconds))
    try:
        serialized = json.dumps(value, default=str)
        client.setex(key, ttl, serialized)
        return True
    except Exception as exc:
        _log_redis_warning(f"set({key})", exc)
        return False


def cache_delete(key: str) -> int:
    """Delete a single cache key; returns deleted count or 0 on error."""
    client = get_redis_client()
    if client is None:
        return 0
    try:
        return int(client.delete(key) or 0)
    except Exception as exc:
        _log_redis_warning(f"delete({key})", exc)
        return 0


def cache_delete_pattern(pattern: str) -> int:
    """Delete all keys matching pattern via SCAN; returns deleted count or 0 on error."""
    client = get_redis_client()
    if client is None:
        return 0
    try:
        keys = list(client.scan_iter(match=pattern, count=200))
        if not keys:
            return 0
        return int(client.delete(*keys) or 0)
    except Exception as exc:
        _log_redis_warning(f"delete_pattern({pattern})", exc)
        return 0


def invalidate_public_catalog_caches() -> None:
    """Invalidate public homepage, ranking, and category Redis caches."""
    cache_delete_pattern("mh:homepage:*")
    cache_delete_pattern("mh:categories:*")


# ---------------------------------------------------------------------------
# Pub/Sub Event Publishing + In-Process Async Fallback
# ---------------------------------------------------------------------------


def subscribe_in_process(
    channel: str,
    loop: asyncio.AbstractEventLoop | None = None,
    maxsize: int = 100,
) -> tuple[asyncio.AbstractEventLoop, asyncio.Queue[str]]:
    """Register an async queue subscriber for in-process Pub/Sub fallback."""
    target_loop = loop or asyncio.get_running_loop()
    queue: asyncio.Queue[str] = asyncio.Queue(maxsize=maxsize)
    with _inproc_lock:
        _inproc_subscribers[channel].add((target_loop, queue))
    return target_loop, queue


def unsubscribe_in_process(
    channel: str,
    subscriber: tuple[asyncio.AbstractEventLoop, asyncio.Queue[str]],
) -> None:
    """Unregister an in-process queue subscriber."""
    with _inproc_lock:
        subs = _inproc_subscribers.get(channel)
        if subs:
            subs.discard(subscriber)
            if not subs:
                _inproc_subscribers.pop(channel, None)


def _enqueue_nonblocking(queue: asyncio.Queue[str], message: str) -> None:
    if queue.full():
        try:
            queue.get_nowait()
        except asyncio.QueueEmpty:
            pass
    try:
        queue.put_nowait(message)
    except asyncio.QueueFull:
        pass


def publish_in_process(channel: str, message: str) -> int:
    """Deliver a serialized message to all active in-process subscribers for channel."""
    with _inproc_lock:
        subs = list(_inproc_subscribers.get(channel, ()))
    delivered = 0
    for target_loop, queue in subs:
        if target_loop.is_closed():
            continue
        try:
            target_loop.call_soon_threadsafe(_enqueue_nonblocking, queue, message)
            delivered += 1
        except Exception as exc:
            logger.debug("Failed to enqueue in-process SSE event: %s", exc)
    return delivered


def publish_event(channel: str, payload: dict[str, Any]) -> bool:
    """Publish a JSON event to Redis Pub/Sub and always fan out to in-process subscribers."""
    message = json.dumps(payload, default=str)
    # Always fan out to in-process subscribers in the current process
    publish_in_process(channel, message)

    client = get_redis_client()
    if client is None:
        return True
    try:
        client.publish(channel, message)
        return True
    except Exception as exc:
        _log_redis_warning(f"publish({channel})", exc)
        return False
