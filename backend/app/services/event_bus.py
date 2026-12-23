"""SSE domain event bus backed by Redis Pub/Sub with in-process async fallback."""

from __future__ import annotations

import asyncio
import json
import logging
import threading
import uuid
from collections.abc import AsyncIterator
from datetime import datetime, timezone
from typing import Any

from fastapi import Request
from sqlalchemy import event as sa_event
from sqlalchemy.orm import Session

from app.core.cache import (
    get_redis_client,
    publish_event,
    subscribe_in_process,
    unsubscribe_in_process,
)
from app.core.observability import dec_sse_connections, inc_sse_connections

logger = logging.getLogger("markethub.event_bus")


def seller_channel(seller_id: int) -> str:
    return f"mh:seller:{int(seller_id)}"


def order_channel(order_id: int) -> str:
    return f"mh:order:{int(order_id)}"


def build_event_envelope(
    event_type: str,
    entity_id: int | str,
    data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Create a structured lightweight JSON event envelope (no sensitive PII)."""
    return {
        "event_id": str(uuid.uuid4()),
        "event": event_type,
        "entity_id": entity_id,
        "data": data or {},
        "created_at": datetime.now(timezone.utc).isoformat(),
    }


def emit_domain_event(
    channel: str,
    event_type: str,
    entity_id: int | str,
    data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Publish a structured domain event immediately to Redis / in-process subscribers."""
    envelope = build_event_envelope(event_type, entity_id, data)
    publish_event(channel, envelope)
    return envelope


def emit_after_commit(
    db: Session | None,
    channel: str,
    event_type: str,
    entity_id: int | str,
    data: dict[str, Any] | None = None,
) -> None:
    """Emit a domain event strictly AFTER the SQLAlchemy transaction commits."""
    if db is None:
        emit_domain_event(channel, event_type, entity_id, data)
        return

    if not db.in_transaction():
        db.begin()

    pending: list[tuple[str, str, int | str, dict[str, Any] | None]] = db.info.setdefault(
        "_pending_sse_events", []
    )
    pending.append((channel, event_type, entity_id, data))

    if not db.info.get("_sse_hooks_registered"):
        db.info["_sse_hooks_registered"] = True

        @sa_event.listens_for(db, "after_commit")
        def _flush_on_commit(session: Session) -> None:
            events = session.info.pop("_pending_sse_events", [])
            for ch, ev_t, eid, payload in events:
                try:
                    emit_domain_event(ch, ev_t, eid, payload)
                except Exception as exc:
                    logger.warning("Post-commit event emit failed for %s: %s", ch, exc)

        @sa_event.listens_for(db, "after_soft_rollback")
        def _clear_on_rollback(session: Session, _previous_transaction: Any) -> None:
            session.info.pop("_pending_sse_events", None)


def format_sse_message(envelope: dict[str, Any]) -> str:
    """Format an event envelope as an SSE frame."""
    event_id = envelope.get("event_id", "")
    event_type = envelope.get("event", "message")
    payload = json.dumps(envelope, default=str)
    return f"id: {event_id}\nevent: {event_type}\ndata: {payload}\n\n"


async def stream_channel_events(
    request: Request,
    channel: str,
    heartbeat_seconds: float = 15.0,
    max_events: int | None = None,
) -> AsyncIterator[str]:
    """Async generator yielding SSE frames and periodic `: ping` heartbeats."""
    loop = asyncio.get_running_loop()
    subscriber = subscribe_in_process(channel, loop=loop, maxsize=100)
    _, queue = subscriber

    redis_stop = threading.Event()
    redis_thread: threading.Thread | None = None

    client = get_redis_client()
    if client is not None:
        def _redis_pump() -> None:
            pubsub = None
            try:
                pubsub = client.pubsub(ignore_subscribe_messages=True)
                pubsub.subscribe(channel)
                while not redis_stop.is_set():
                    msg = pubsub.get_message(timeout=1.0)
                    if msg and msg.get("type") == "message":
                        raw = msg.get("data")
                        if isinstance(raw, str):
                            from app.core.cache import _enqueue_nonblocking

                            loop.call_soon_threadsafe(_enqueue_nonblocking, queue, raw)
            except Exception as exc:
                logger.warning("Redis Pub/Sub listener stopped for %s: %s", channel, exc)
            finally:
                if pubsub is not None:
                    try:
                        pubsub.unsubscribe(channel)
                        pubsub.close()
                    except Exception as exc:
                        logger.debug("Error closing Redis pubsub for %s: %s", channel, exc)

        redis_thread = threading.Thread(target=_redis_pump, daemon=True, name=f"SSE-Redis-{channel}")
        redis_thread.start()

    seen_ids: set[str] = set()
    sent_count = 0
    inc_sse_connections()
    try:
        while True:
            if await request.is_disconnected():
                break
            if max_events is not None and sent_count >= max_events:
                break
            try:
                raw_msg = await asyncio.wait_for(queue.get(), timeout=heartbeat_seconds)
                try:
                    envelope = json.loads(raw_msg)
                except Exception as exc:
                    logger.debug("Discarding malformed SSE JSON message on %s: %s", channel, exc)
                    continue
                ev_id = str(envelope.get("event_id") or "")
                if ev_id and ev_id in seen_ids:
                    continue
                if ev_id:
                    seen_ids.add(ev_id)
                    if len(seen_ids) > 500:
                        seen_ids.clear()
                yield format_sse_message(envelope)
                sent_count += 1
            except asyncio.TimeoutError:
                if await request.is_disconnected():
                    break
                yield ": ping\n\n"
    finally:
        dec_sse_connections()
        redis_stop.set()
        unsubscribe_in_process(channel, subscriber)
        if redis_thread is not None and redis_thread.is_alive():
            redis_thread.join(timeout=1.5)
