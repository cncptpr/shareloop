from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import User
from src.models.openapi import SubmitItemRatingRequest, SubmitUserRatingRequest
from src.services import ratings as ratings_service
from src.ws.error import WsError


async def handle_submit_user_rating(
    data: dict, user: User | None, db: AsyncSession
):
    from src.dependencies import require_user

    auth_user = require_user(user)
    request_id = data["request_id"]
    body = SubmitUserRatingRequest(**data)
    result, rating = await ratings_service.submit_user_rating(db, request_id, auth_user.id, body)
    if result == "ok" and rating is not None:
        return rating.model_dump(mode="json", by_alias=True)
    if result == "not_found":
        raise WsError(404, "Not found")
    if result == "forbidden":
        raise WsError(403, "Forbidden")
    if result == "conflict":
        raise WsError(409, "Already rated")
    raise WsError(400, "Bad request")


async def handle_submit_item_rating(
    data: dict, user: User | None, db: AsyncSession
):
    from src.dependencies import require_user

    auth_user = require_user(user)
    request_id = data["request_id"]
    body = SubmitItemRatingRequest(**data)
    result, rating = await ratings_service.submit_item_rating(db, request_id, auth_user.id, body)
    if result == "ok" and rating is not None:
        return rating.model_dump(mode="json", by_alias=True)
    if result == "not_found":
        raise WsError(404, "Not found")
    if result == "forbidden":
        raise WsError(403, "Forbidden")
    if result == "conflict":
        raise WsError(409, "Already rated")
    raise WsError(400, "Bad request")
