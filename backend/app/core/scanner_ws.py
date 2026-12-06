"""Real-time WebSocket & Pub/Sub broker for mobile scanner <-> desktop counter sync.

- Cloud / multi-worker (when REDIS_URL is set): uses Redis Pub/Sub channel `mediverse:scanner:<session_id>`.
- Desktop / offline / single / LAN server (no Redis): uses a lightweight in-process asyncio pub/sub hub.
"""
from __future__ import annotations

import asyncio
import json
import logging
from collections import defaultdict
from typing import Any, Optional

from fastapi import WebSocket

logger = logging.getLogger("billing.scanner_ws")


class ScannerBroker:
    """Pub/Sub hub supporting both local in-memory fan-out and optional Redis Pub/Sub."""

    def __init__(self) -> None:
        # session_id -> set of (role, WebSocket) where role in ("desktop", "mobile")
        self._sockets: dict[str, set[tuple[str, WebSocket]]] = defaultdict(set)
        self._redis_url: Optional[str] = None
        self._redis_pub = None
        self._listener_tasks: dict[str, asyncio.Task] = {}

    def configure_redis(self, redis_url: Optional[str]) -> None:
        self._redis_url = (redis_url or "").strip() or None

    async def _get_redis_pub(self):
        if not self._redis_url:
            return None
        if self._redis_pub is None:
            import redis.asyncio as aioredis
            self._redis_pub = aioredis.from_url(self._redis_url, decode_responses=True)
        return self._redis_pub

    async def register(self, session_id: str, role: str, ws: WebSocket) -> None:
        self._sockets[session_id].add((role, ws))
        if self._redis_url and session_id not in self._listener_tasks:
            self._listener_tasks[session_id] = asyncio.create_task(self._redis_subscribe_loop(session_id))

    async def unregister(self, session_id: str, role: str, ws: WebSocket) -> None:
        peers = self._sockets.get(session_id)
        if peers:
            peers.discard((role, ws))
            if not peers:
                self._sockets.pop(session_id, None)
                task = self._listener_tasks.pop(session_id, None)
                if task:
                    task.cancel()

    def active_counts(self, session_id: str) -> dict[str, int]:
        peers = self._sockets.get(session_id, set())
        return {
            "desktop": sum(1 for r, _ in peers if r == "desktop"),
            "mobile": sum(1 for r, _ in peers if r == "mobile"),
        }

    async def publish(self, session_id: str, payload: dict[str, Any], *, target_role: Optional[str] = None) -> None:
        envelope = {"target_role": target_role, "payload": payload}
        pub = await self._get_redis_pub()
        if pub is not None:
            try:
                await pub.publish(f"mediverse:scanner:{session_id}", json.dumps(envelope))
                return
            except Exception as exc:
                logger.warning("Redis publish failed, falling back to local delivery: %s", exc)
        await self._deliver_local(session_id, envelope)

    async def _deliver_local(self, session_id: str, envelope: dict[str, Any]) -> None:
        peers = list(self._sockets.get(session_id, set()))
        if not peers:
            return
        target_role = envelope.get("target_role")
        msg = json.dumps(envelope["payload"])
        dead: list[tuple[str, WebSocket]] = []
        for role, ws in peers:
            if target_role and role != target_role:
                continue
            try:
                await ws.send_text(msg)
            except Exception:
                dead.append((role, ws))
        for item in dead:
            await self.unregister(session_id, item[0], item[1])

    async def _redis_subscribe_loop(self, session_id: str) -> None:
        if not self._redis_url:
            return
        import redis.asyncio as aioredis
        client = aioredis.from_url(self._redis_url, decode_responses=True)
        pubsub = client.pubsub()
        channel = f"mediverse:scanner:{session_id}"
        try:
            await pubsub.subscribe(channel)
            async for message in pubsub.listen():
                if message.get("type") != "message":
                    continue
                try:
                    envelope = json.loads(message["data"])
                except Exception:
                    continue
                await self._deliver_local(session_id, envelope)
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            logger.warning("Redis subscribe loop ended for %s: %s", session_id, exc)
        finally:
            try:
                await pubsub.unsubscribe(channel)
                await pubsub.close()
                await client.close()
            except Exception:
                pass


broker = ScannerBroker()
