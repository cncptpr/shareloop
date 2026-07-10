from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import User
from src.models.openapi import CreateOfferRequest, SendMessageRequest
from src.services import renting as renting_service
from src.ws.error import WsError


async def handle_create_rent_request(
    data: dict, user: User | None, db: AsyncSession
):
    from src.dependencies import require_user

    auth_user = require_user(user)
    item_id = data["item_id"]
    result = await renting_service.create_rent_request(db, auth_user.id, item_id)
    if result is None:
        raise WsError(500, "Failed to create rent request")
    return {"id": result.id}


async def handle_list_rent_requests(
    data: dict, user: User | None, db: AsyncSession
):
    from src.dependencies import require_user

    auth_user = require_user(user)
    result = await renting_service.get_rent_requests(db, auth_user.id)
    return [r.model_dump(mode="json", by_alias=True) for r in result]


async def handle_get_rent_request(
    data: dict, user: User | None, db: AsyncSession
):
    from src.dependencies import require_user

    auth_user = require_user(user)
    request_id = data["request_id"]
    result = await renting_service.get_rent_request_by_id(db, request_id, auth_user.id)
    if result is None:
        raise WsError(404, "Rent request not found")
    return result.model_dump(mode="json", by_alias=True)


async def handle_mark_rent_request_read(
    data: dict, user: User | None, db: AsyncSession
):
    from src.dependencies import require_user

    auth_user = require_user(user)
    request_id = data["request_id"]
    ok = await renting_service.mark_rent_request_read(db, request_id, auth_user.id)
    if not ok:
        raise WsError(404, "Rent request not found")
    return None


async def handle_send_message(
    data: dict, user: User | None, db: AsyncSession
):
    from src.dependencies import require_user

    auth_user = require_user(user)
    request_id = data["request_id"]
    body = SendMessageRequest(**data)
    msg = await renting_service.send_message(db, request_id, auth_user.id, body.content)
    if msg is None:
        raise WsError(404, "Rent request not found")
    return None


async def handle_create_offer(
    data: dict, user: User | None, db: AsyncSession
):
    from src.dependencies import require_user

    auth_user = require_user(user)
    request_id = data["request_id"]
    body = CreateOfferRequest(**data)
    offer = await renting_service.create_offer(
        db,
        request_id,
        auth_user.id,
        body.start_date.isoformat()
        if hasattr(body.start_date, "isoformat")
        else str(body.start_date),
        body.end_date.isoformat() if hasattr(body.end_date, "isoformat") else str(body.end_date),
    )
    if offer is None:
        raise WsError(404, "Rent request not found")
    return None


async def handle_accept_offer(
    data: dict, user: User | None, db: AsyncSession
):
    from src.dependencies import require_user

    auth_user = require_user(user)
    offer_id = data["offer_id"]
    offer = await renting_service.accept_offer(db, offer_id, auth_user.id)
    if offer is None:
        raise WsError(404, "Offer not found")
    return {"rent_request_id": offer.rent_request_id}


async def handle_confirm_borrow(
    data: dict, user: User | None, db: AsyncSession
):
    from src.dependencies import require_user

    auth_user = require_user(user)
    request_id = data["request_id"]
    detail = await renting_service.confirm_borrow(db, request_id, auth_user.id)
    if detail is None:
        raise WsError(403, "Forbidden")
    return None


async def handle_confirm_return(
    data: dict, user: User | None, db: AsyncSession
):
    from src.dependencies import require_user

    auth_user = require_user(user)
    request_id = data["request_id"]
    detail = await renting_service.confirm_return(db, request_id, auth_user.id)
    if detail is None:
        raise WsError(403, "Forbidden")
    return None
