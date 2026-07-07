import json

from sqlalchemy.ext.asyncio import AsyncSession

from src.notifications.registry import registry
from src.services import renting as renting_service


async def notify_rent_request_participant(
    db: AsyncSession,
    request_id: int,
    current_user_id: int,
    event_type: str,
    data: dict,
):
    detail = await renting_service.get_rent_request_by_id(db, request_id, current_user_id)
    if detail is None:
        return
    other_id = detail.requester.id if current_user_id != detail.requester.id else detail.owner_id
    payload = json.dumps(
        {
            "type": event_type,
            "rent_request_id": request_id,
            "data": data,
        }
    )
    await registry.notify(other_id, payload)
