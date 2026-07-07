from collections.abc import Awaitable, Callable
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import User

WsHandler = Callable[[dict[str, Any], User | None, AsyncSession], Awaitable[Any]]


class WsDispatcher:
    def __init__(self):
        self._handlers: dict[str, WsHandler] = {}

    def register(self, action: str) -> Callable[[WsHandler], WsHandler]:
        def decorator(func: WsHandler) -> WsHandler:
            self._handlers[action] = func
            return func
        return decorator

    def register_all(self, mapping: dict[str, WsHandler]):
        self._handlers.update(mapping)

    async def dispatch(
        self, action: str, data: dict[str, Any], user: User | None, db: AsyncSession
    ) -> Any:
        handler = self._handlers.get(action)
        if handler is None:
            from src.ws.error import WsError
            raise WsError(400, f"Unknown action: {action}")
        return await handler(data, user, db)
