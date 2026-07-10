from __future__ import annotations

import asyncio
import json
import logging
from collections import defaultdict
from collections.abc import Callable
from typing import Any

from fastapi import WebSocket

logger = logging.getLogger(__name__)


class SubscriptionRegistry:
    def __init__(self):
        self._connections: dict[str, WebSocket] = {}
        self._user_connections: dict[int, set[str]] = defaultdict(set)
        self._conn_users: dict[str, int] = {}

        # (topic, topic_id | None) -> set[conn_id]
        self._topic_connections: dict[tuple[str, int | None], set[str]] = defaultdict(set)
        # conn_id -> set[(topic, topic_id | None)]
        self._connection_topics: dict[str, set[tuple[str, int | None]]] = defaultdict(set)

        self._lock = asyncio.Lock()

    async def register_connection(self, conn_id: str, ws: WebSocket):
        async with self._lock:
            self._connections[conn_id] = ws
        logger.info("Connection registered: %s", conn_id)

    async def authenticate(self, conn_id: str, user_id: int):
        async with self._lock:
            old = self._conn_users.get(conn_id)
            if old is not None:
                self._user_connections[old].discard(conn_id)
            self._conn_users[conn_id] = user_id
            self._user_connections[user_id].add(conn_id)
        logger.info("Connection %s authenticated as user %d", conn_id, user_id)

    async def _get_connection_user(self, conn_id: str) -> int | None:
        async with self._lock:
            return self._conn_users.get(conn_id)

    async def subscribe(
        self, conn_id: str, topic: str, topic_id: int | None = None
    ):
        key = (topic, topic_id)
        async with self._lock:
            self._topic_connections[key].add(conn_id)
            self._connection_topics[conn_id].add(key)
        logger.info("Subscribed %s to %s (topic_id=%s)", conn_id, topic, topic_id)

    async def unsubscribe(
        self, conn_id: str, topic: str, topic_id: int | None = None
    ):
        key = (topic, topic_id)
        async with self._lock:
            self._topic_connections[key].discard(conn_id)
            if not self._topic_connections[key]:
                del self._topic_connections[key]
            self._connection_topics[conn_id].discard(key)
        logger.info("Unsubscribed %s from %s (topic_id=%s)", conn_id, topic, topic_id)

    async def unregister_connection(self, conn_id: str):
        async with self._lock:
            topics = self._connection_topics.pop(conn_id, set())
            for key in topics:
                self._topic_connections[key].discard(conn_id)
                if not self._topic_connections[key]:
                    del self._topic_connections[key]
            self._connections.pop(conn_id, None)
            uid = self._conn_users.pop(conn_id, None)
            if uid is not None:
                self._user_connections[uid].discard(conn_id)
                if not self._user_connections[uid]:
                    del self._user_connections[uid]
        logger.info(
            "Unregistered connection %s (%d topics, user=%s)",
            conn_id,
            len(topics),
            uid,
        )

    async def broadcast(
        self,
        topic: str,
        topic_id: int | None,
        data: Any,
        *,
        exclude_conn_id: str | None = None,
    ):
        key = (topic, topic_id)
        async with self._lock:
            targets = list(self._topic_connections.get(key, set()))
        sent = 0
        for conn_id in targets:
            if conn_id == exclude_conn_id:
                continue
            ws = self._connections.get(conn_id)
            if ws is None:
                continue
            payload = json.dumps(
                {
                    "type": "update",
                    "topic": topic,
                    "topic_id": topic_id,
                    "data": data,
                }
            )
            try:
                await ws.send_text(payload)
                sent += 1
            except Exception:
                logger.warning("Failed to send update to %s", conn_id)
        if sent:
            logger.debug(
                "Broadcast %s (topic_id=%s) to %d connections",
                topic, topic_id, sent,
            )


sub_registry = SubscriptionRegistry()

TOPIC_FETCH: dict[str, tuple[str, Callable[[int | None], dict]]] = {
    "items": ("items:get", lambda topic_id: {"item_id": topic_id}),
    "items.edit": ("items:get-edit", lambda topic_id: {"item_id": topic_id}),
    "items.booked-dates": (
        "items:booked-dates",
        lambda topic_id: {"item_id": topic_id},
    ),
    "rent-requests": (
        "rent-requests:get",
        lambda topic_id: {"request_id": topic_id},
    ),
    "users.profile": (
        "users:profile:get",
        lambda topic_id: {"user_id": topic_id},
    ),
    "users.items": ("users:items", lambda topic_id: {"user_id": topic_id}),
    "users.ratings": ("users:ratings", lambda topic_id: {"user_id": topic_id}),
}

ACTION_BROADCAST: dict[str, Callable[[dict, dict], list[tuple[str, int | None]]]] = {
    "items:create": lambda data, result: [("items", result["id"])],
    "items:update": lambda data, result: [("items", data["item_id"])],
    "items:delete": lambda data, result: [("items", data["item_id"])],
    "items:images:upload": lambda data, result: [("items", data["item_id"])],
    "items:images:edit": lambda data, result: [("items", data["item_id"])],
    "rent-requests:messages:send": lambda data, result: [
        ("rent-requests", data["request_id"])
    ],
    "rent-requests:offers:create": lambda data, result: [
        ("rent-requests", data["request_id"])
    ],
    "offers:accept": lambda data, result: [
        ("rent-requests", result["rent_request_id"])
    ],
    "rent-requests:confirm-borrow": lambda data, result: [
        ("rent-requests", data["request_id"])
    ],
    "rent-requests:confirm-return": lambda data, result: [
        ("rent-requests", data["request_id"])
    ],
    "rent-requests:mark-read": lambda data, result: [
        ("rent-requests", data["request_id"])
    ],
    "ratings:user:submit": lambda data, result: [
        ("rent-requests", data["request_id"])
    ],
    "ratings:item:submit": lambda data, result: [
        ("rent-requests", data["request_id"])
    ],
    "users:profile:update": lambda data, result: [
        ("users.profile", data["user_id"])
    ],
    "users:avatar:upload": lambda data, result: [
        ("users.profile", data["user_id"])
    ],
    "users:avatar:delete": lambda data, result: [
        ("users.profile", data["user_id"])
    ],
}
