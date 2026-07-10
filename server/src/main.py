import asyncio
import json
import logging
import os
import uuid
from datetime import UTC
from typing import Any

from alembic.config import Config
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from sqlalchemy import select
from starlette.middleware.cors import CORSMiddleware

from alembic import command
from src.config import settings
from src.database import async_session_factory
from src.db.models import SeedMeta, User
from src.handlers import images
from src.notifications.registry import registry
from src.seeding.reader import load_and_validate
from src.seeding.state import set_seeding_available
from src.ws.dispatcher import WsDispatcher
from src.ws.error import WsError
from src.ws.handlers import register_all as register_ws_handlers
from src.ws.handlers.auth import handle_logout
from src.ws.subscriptions import (
    ACTION_BROADCAST,
    TOPIC_FETCH,
    sub_registry,
)

ws_dispatcher = WsDispatcher()
register_ws_handlers(ws_dispatcher)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("shareloop")


def _check_uploads_writable():
    probe = os.path.join(settings.uploads_dir, ".write_probe")
    try:
        with open(probe, "w") as f:
            f.write("probe")
        os.remove(probe)
    except OSError:
        logger.error(
            "Uploads dir '%s' is not writable – file uploads and seeding will fail",
            settings.uploads_dir,
        )


app = FastAPI(title="Shareloop API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(images.router)


@app.on_event("startup")
async def startup():
    os.makedirs(settings.uploads_dir, exist_ok=True)
    _check_uploads_writable()
    await run_alembic_migrations()
    await init_seeding()


async def init_seeding():
    seed_data = load_and_validate(settings.seeding_dir)
    if seed_data is None:
        set_seeding_available(False)
        logger.warning("Seeding data.yaml nicht gefunden oder ungültig – Seeding deaktiviert")
        return

    set_seeding_available(True)
    logger.info("Seeding data.yaml gefunden und gültig – Seeding aktiviert")

    async with async_session_factory() as db:
        result = await db.execute(select(SeedMeta).where(SeedMeta.id == 1))
        if result.scalar_one_or_none() is None:
            db.add(SeedMeta(id=1))
            await db.commit()
            logger.info("SeedMeta Zeile angelegt")


async def run_alembic_migrations():
    alembic_cfg = Config("alembic.ini")
    database_url = settings.database_url.replace("postgres://", "postgresql+asyncpg://")
    alembic_cfg.set_main_option("sqlalchemy.url", database_url)
    loop = asyncio.get_running_loop()
    await loop.run_in_executor(None, command.upgrade, alembic_cfg, "head")


def _build_response(req_id: str | None, action: str, status: str, data: Any = None, error: dict | None = None, topic: str | None = None, topic_id: int | None = None) -> str:
    msg: dict = {"id": req_id, "type": action, "status": status}
    if topic is not None:
        msg["topic"] = topic
    if topic_id is not None:
        msg["topic_id"] = topic_id
    if status == "ok":
        msg["data"] = data
    else:
        msg["error"] = error
    return json.dumps(msg)


async def _handle_sub(ws: WebSocket, conn_id: str, req_id: str | None, msg: dict, auth_user: User | None):
    topic = msg.get("topic")
    topic_id = msg.get("topic_id")

    if not topic:
        await ws.send_text(_build_response(req_id, "sub", "error", error={"code": 400, "message": "Missing 'topic'"}))
        return

    handler_info = TOPIC_FETCH.get(topic)
    if handler_info is None:
        await ws.send_text(_build_response(req_id, "sub", "error", error={"code": 400, "message": f"Unknown topic: {topic}"}))
        return

    handler_name, params_fn = handler_info
    params = params_fn(topic_id)

    async with async_session_factory() as db:
        try:
            data = await ws_dispatcher.dispatch(handler_name, params, auth_user, db)
        except WsError as e:
            await ws.send_text(_build_response(req_id, "sub", "error", error={"code": e.code, "message": e.message}, topic=topic, topic_id=topic_id))
            return

    await sub_registry.subscribe(conn_id, topic, topic_id)
    logger.info("Subscribed conn=%s topic=%s topic_id=%s", conn_id, topic, topic_id)
    await ws.send_text(_build_response(req_id, "sub", "ok", data=data, topic=topic, topic_id=topic_id))


async def _handle_unsub(ws: WebSocket, conn_id: str, req_id: str | None, msg: dict):
    topic = msg.get("topic")
    topic_id = msg.get("topic_id")

    if not topic:
        await ws.send_text(_build_response(req_id, "unsub", "error", error={"code": 400, "message": "Missing 'topic'"}))
        return

    await sub_registry.unsubscribe(conn_id, topic, topic_id)
    logger.info("Unsubscribed conn=%s topic=%s topic_id=%s", conn_id, topic, topic_id)
    await ws.send_text(_build_response(req_id, "unsub", "ok", topic=topic, topic_id=topic_id))


async def _broadcast_after_dispatch(action: str, msg_data: dict, result: Any, auth_user: User | None):
    topic_fn = ACTION_BROADCAST.get(action)
    if topic_fn is None:
        return

    targets = topic_fn(msg_data, result)
    for target_topic, target_topic_id in targets:
        fetch_info = TOPIC_FETCH.get(target_topic)
        if fetch_info is None:
            continue

        handler_name, params_fn = fetch_info
        params = params_fn(target_topic_id)

        async with async_session_factory() as db:
            try:
                full_state = await ws_dispatcher.dispatch(handler_name, params, auth_user, db)
            except WsError:
                logger.warning("Broadcast re-fetch failed for %s (topic_id=%s) – sending null", target_topic, target_topic_id)
                full_state = None

        await sub_registry.broadcast(target_topic, target_topic_id, full_state)


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await ws.accept()
    conn_id = str(uuid.uuid4())
    await sub_registry.register_connection(conn_id, ws)

    auth_user: User | None = None
    auth_subject: int | None = None
    auth_token_hash: str | None = None

    try:
        while True:
            raw = await ws.receive_text()
            req_id = None
            action = None
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                await ws.send_text(
                    json.dumps(
                        {
                            "id": None,
                            "type": None,
                            "status": "error",
                            "error": {"code": 400, "message": "Invalid JSON"},
                        }
                    )
                )
                continue

            # Handle inline auth (optional — once per connection)
            if msg.get("type") == "auth" and auth_subject is None:
                token = msg.get("token")
                if not token:
                    await ws.send_text(json.dumps({"type": "auth", "status": "error"}))
                    continue
                from src.auth.tokens import hash_token

                auth_token_hash = hash_token(token)
                from datetime import datetime

                from src.db.models import Session as SessionModel

                async with async_session_factory() as db:
                    result = await db.execute(
                        select(SessionModel).where(
                            SessionModel.token_hash == auth_token_hash,
                            SessionModel.expires_at > datetime.now(UTC),
                        )
                    )
                    session = result.scalar_one_or_none()
                    if session is None:
                        await ws.send_text(
                            json.dumps({"type": "auth", "status": "error"})
                        )
                        continue
                    result = await db.execute(
                        select(User).where(User.id == session.user_id)
                    )
                    auth_user = result.scalar_one_or_none()
                    if auth_user is None:
                        await ws.send_text(
                            json.dumps({"type": "auth", "status": "error"})
                        )
                        continue
                auth_subject = auth_user.id
                await registry.register(auth_subject, ws)
                await sub_registry.authenticate(conn_id, auth_subject)
                await ws.send_text(json.dumps({"type": "auth", "status": "ok"}))
                logger.info("Authenticated conn=%s as user=%d", conn_id, auth_subject)
                continue

            req_id = msg.get("id")
            action = msg.get("type")
            msg_data = msg.get("data", {})

            if not action:
                await ws.send_text(
                    json.dumps(
                        {
                            "id": req_id,
                            "type": action,
                            "status": "error",
                            "error": {"code": 400, "message": "Missing 'type' field"},
                        }
                    )
                )
                continue

            # Subscription management
            if action == "sub":
                await _handle_sub(ws, conn_id, req_id, msg_data, auth_user)
                continue

            if action == "unsub":
                await _handle_unsub(ws, conn_id, req_id, msg_data)
                continue

            # Regular action dispatch
            try:
                async with async_session_factory() as db:
                    if action == "auth:logout":
                        result = await handle_logout(msg_data, auth_user, db, auth_token_hash)
                    else:
                        result = await ws_dispatcher.dispatch(action, msg_data, auth_user, db)
                    await ws.send_text(
                        json.dumps(
                            {
                                "id": req_id,
                                "type": action,
                                "status": "ok",
                                "data": result,
                            }
                        )
                    )

                # Broadcast to subscribers after mutation
                await _broadcast_after_dispatch(action, msg_data, result, auth_user)

            except WsError as e:
                await ws.send_text(
                    json.dumps(
                        {
                            "id": req_id,
                            "type": action,
                            "status": "error",
                            "error": {"code": e.code, "message": e.message},
                        }
                    )
                )
            except Exception:
                logger.exception("WS handler error")
                await ws.send_text(
                    json.dumps(
                        {
                            "id": req_id,
                            "type": action,
                            "status": "error",
                            "error": {"code": 500, "message": "Internal server error"},
                        }
                    )
                )
    except WebSocketDisconnect:
        pass
    finally:
        await sub_registry.unregister_connection(conn_id)
        if auth_subject is not None:
            await registry.unregister(auth_subject, ws)
        logger.info("Connection closed: %s", conn_id)
