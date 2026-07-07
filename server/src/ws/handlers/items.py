import base64
import os
import uuid as uuid_pkg

from geoalchemy2 import Geography as GeoAlchemyGeography
from geoalchemy2 import Geometry
from sqlalchemy import func as sa_func
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from src.config import settings
from src.db.models import Item, ItemImage, Profile
from src.models.openapi import (
    CreateItemRequest,
    CreateItemResponse,
    EditItemImagesRequest,
    ItemDetail,
    ItemEditDetail,
    ItemSearchRequest,
    Person,
    UpdateItemRequest,
    UploadItemImageRequest,
    UploadItemImageResponse,
)
from src.models.openapi import (
    ItemRating as ApiItemRating,
)
from src.services.featured_items import get_featured_items
from src.services.search import search_items
from src.ws.error import WsError


async def handle_featured_items(
    data: dict, user: object | None, db: AsyncSession
):
    from src.models.openapi import LatLng

    location = None
    if data and "lat" in data and "lng" in data:
        location = LatLng(lat=data["lat"], lng=data["lng"])
    items = await get_featured_items(db, location)
    return [i.model_dump(mode="json", by_alias=True) for i in items]


async def handle_search_items(
    data: dict, user: object | None, db: AsyncSession
):
    body = ItemSearchRequest(**data) if data else None
    if body is None:
        return []
    items = await search_items(db, body)
    return [i.model_dump(mode="json", by_alias=True) for i in items]


async def handle_create_item(
    data: dict, user: object | None, db: AsyncSession
):
    from src.dependencies import require_user

    auth_user = require_user(user)
    body = CreateItemRequest(**data)
    if not body.city or not body.postal_code:
        raise WsError(500, "City and postal code are required")

    item = Item(
        title=body.title,
        description=body.description,
        author_id=auth_user.id,
        score=0.0,
        location=sa_func.st_setsrid(sa_func.st_makepoint(body.lng, body.lat), 4326).cast(
            GeoAlchemyGeography(srid=4326)
        ),
        city=body.city,
        postal_code=body.postal_code,
        category=body.category,
        price_per_day=body.price_per_day,
    )
    db.add(item)
    await db.commit()
    await db.refresh(item)
    return CreateItemResponse(id=item.id).model_dump(mode="json", by_alias=True)


async def handle_get_item(
    data: dict, user: object | None, db: AsyncSession
):
    item_id = data["item_id"]
    result = await db.execute(
        select(
            Item.id,
            Item.title,
            Item.description,
            Profile.name.label("author_name"),
            Item.author_id,
            Item.score,
            Item.city,
            Item.postal_code,
            Item.category,
            Item.price_per_day,
            sa_func.to_char(Item.created_at, "YYYY-MM-DDThh24:mi:ssZ").label("created_at"),
        )
        .select_from(Item)
        .join(Profile, Profile.id == Item.author_id)
        .where(Item.id == item_id)
    )
    row = result.one_or_none()
    if row is None:
        raise WsError(404, "Item not found")

    img_result = await db.execute(
        select(ItemImage.id)
        .where(ItemImage.item_id == item_id)
        .order_by(ItemImage.sort_order, ItemImage.created_at)
    )
    image_uuids = [str(r[0]) for r in img_result.all()]

    from src.db.models import ItemRating

    rating_result = await db.execute(
        select(ItemRating, Profile)
        .join(Profile, Profile.id == ItemRating.reviewer_id)
        .where(ItemRating.item_id == item_id)
        .order_by(ItemRating.created_at.desc())
    )
    rating_rows = rating_result.all()
    item_ratings = [
        ApiItemRating(
            id=rating.id,
            rent_request_id=rating.rent_request_id,
            item_id=rating.item_id,
            reviewer=Person(id=reviewer.id, name=reviewer.name),
            condition=rating.condition,
            cleanliness=rating.cleanliness,
            overall=rating.overall,
            comment=rating.comment,
            created_at=rating.created_at.isoformat().replace("+00:00", "Z"),
        )
        for rating, reviewer in rating_rows
    ]

    return ItemDetail(
        id=row.id,
        title=row.title,
        description=row.description,
        author=Person(id=row.author_id, name=row.author_name),
        score=row.score,
        city=row.city,
        postal_code=row.postal_code,
        image_uuids=image_uuids,
        category=row.category,
        price_per_day=row.price_per_day,
        created_at=row.created_at,
        item_rating_count=len(item_ratings),
        item_ratings=item_ratings,
    ).model_dump(mode="json", by_alias=True)


async def handle_get_booked_dates(
    data: dict, user: object | None, db: AsyncSession
):
    from src.db.models import RentOffer, RentRequest

    item_id = data["item_id"]
    item = await db.get(Item, item_id)
    if item is None:
        raise WsError(404, "Item not found")

    result = await db.execute(
        select(RentOffer.start_date, RentOffer.end_date)
        .join(RentRequest, RentOffer.id == RentRequest.latest_accepted_offer_id)
        .where(
            RentRequest.item_id == item_id,
            RentRequest.returned_at.is_(None),
        )
    )
    return [
        {"startDate": row.start_date.isoformat(), "endDate": row.end_date.isoformat()}
        for row in result.all()
    ]


async def handle_update_item(
    data: dict, user: object | None, db: AsyncSession
):
    from src.dependencies import require_user

    auth_user = require_user(user)
    item_id = data.pop("item_id")
    body = UpdateItemRequest(**data)

    result = await db.execute(select(Item).where(Item.id == item_id))
    item = result.scalar_one_or_none()
    if item is None:
        raise WsError(404, "Item not found")
    if item.author_id != auth_user.id:
        raise WsError(403, "Not the owner")

    if not body.city or not body.postal_code:
        raise WsError(404, "City and postal code are required")

    item.title = body.title
    item.description = body.description
    item.city = body.city
    item.postal_code = body.postal_code
    item.category = body.category
    item.price_per_day = body.price_per_day
    item.location = sa_func.st_setsrid(sa_func.st_makepoint(body.lng, body.lat), 4326).cast(
        GeoAlchemyGeography(srid=4326)
    )
    await db.commit()
    return CreateItemResponse(id=item.id).model_dump(mode="json", by_alias=True)


async def handle_delete_item(
    data: dict, user: object | None, db: AsyncSession
):
    from src.db.models import RentRequest
    from src.dependencies import require_user

    auth_user = require_user(user)
    item_id = data["item_id"]

    result = await db.execute(select(Item).where(Item.id == item_id))
    item = result.scalar_one_or_none()
    if item is None:
        raise WsError(404, "Item not found")
    if item.author_id != auth_user.id:
        raise WsError(403, "Not the owner")

    active = await db.execute(
        select(RentRequest.id)
        .where(
            RentRequest.item_id == item_id,
            RentRequest.borrow_confirmed_at.isnot(None),
            RentRequest.returned_at.is_(None),
        )
        .limit(1)
    )
    if active.scalar_one_or_none() is not None:
        raise WsError(409, "Item has active rent requests")

    img_result = await db.execute(
        select(ItemImage).where(ItemImage.item_id == item_id)
    )
    for img in img_result.scalars().all():
        ext = _detect_ext(img.original_name)
        filepath = os.path.join(settings.uploads_dir, f"{img.id}.{ext}")
        if os.path.exists(filepath):
            os.remove(filepath)

    await db.delete(item)
    await db.commit()
    return None


async def handle_get_item_edit(
    data: dict, user: object | None, db: AsyncSession
):
    from src.dependencies import require_user

    auth_user = require_user(user)
    item_id = data["item_id"]

    result = await db.execute(
        select(
            Item.id,
            Item.title,
            Item.description,
            Profile.name.label("author_name"),
            Item.author_id,
            Item.score,
            Item.city,
            Item.postal_code,
            Item.category,
            Item.price_per_day,
            sa_func.st_x(Item.location.cast(Geometry(srid=4326))).label("lng"),
            sa_func.st_y(Item.location.cast(Geometry(srid=4326))).label("lat"),
            sa_func.to_char(Item.created_at, "YYYY-MM-DDThh24:mi:ssZ").label("created_at"),
        )
        .select_from(Item)
        .join(Profile, Profile.id == Item.author_id)
        .where(Item.id == item_id)
    )
    row = result.one_or_none()
    if row is None:
        raise WsError(404, "Item not found")
    if row.author_id != auth_user.id:
        raise WsError(403, "Not the owner")

    img_result = await db.execute(
        select(ItemImage.id)
        .where(ItemImage.item_id == item_id)
        .order_by(ItemImage.sort_order, ItemImage.created_at)
    )
    image_uuids = [str(r[0]) for r in img_result.all()]

    return ItemEditDetail(
        id=row.id,
        title=row.title,
        description=row.description,
        author=Person(id=row.author_id, name=row.author_name),
        score=row.score,
        city=row.city,
        postal_code=row.postal_code,
        image_uuids=image_uuids,
        category=row.category,
        price_per_day=row.price_per_day,
        lat=row.lat,
        lng=row.lng,
        created_at=row.created_at,
    ).model_dump(mode="json", by_alias=True)


async def handle_upload_item_image(
    data: dict, user: object | None, db: AsyncSession
):
    from src.dependencies import require_user

    auth_user = require_user(user)
    item_id = data["item_id"]
    body = UploadItemImageRequest(**data)

    result = await db.execute(select(Item).where(Item.id == item_id))
    item = result.scalar_one_or_none()
    if item is None:
        raise WsError(404, "Item not found")
    if item.author_id != auth_user.id:
        raise WsError(403, "Not the owner")

    try:
        image_bytes = base64.b64decode(body.data)
    except Exception:
        raise WsError(500, "Invalid image data") from None

    ext, mime = _detect_ext_and_mime(body.filename)
    image_uuid = uuid_pkg.uuid4()
    uuid_string = str(image_uuid)
    filepath = os.path.join(settings.uploads_dir, f"{uuid_string}.{ext}")

    os.makedirs(settings.uploads_dir, exist_ok=True)
    with open(filepath, "wb") as f:
        f.write(image_bytes)

    img = ItemImage(
        id=image_uuid,
        item_id=item_id,
        original_name=body.filename,
        mime_type=mime,
        sort_order=body.sort_order,
    )
    db.add(img)
    try:
        await db.commit()
    except Exception:
        if os.path.exists(filepath):
            os.remove(filepath)
        raise WsError(500, "Failed to save image") from None

    return UploadItemImageResponse(uuid=image_uuid).model_dump(mode="json", by_alias=True)


async def handle_edit_item_images(
    data: dict, user: object | None, db: AsyncSession
):
    from src.dependencies import require_user

    auth_user = require_user(user)
    item_id = data["item_id"]
    body = EditItemImagesRequest(**data)

    result = await db.execute(select(Item).where(Item.id == item_id))
    item = result.scalar_one_or_none()
    if item is None:
        raise WsError(404, "Item not found")
    if item.author_id != auth_user.id:
        raise WsError(403, "Not the owner")

    for uuid_str in body.delete:
        try:
            parsed = uuid_pkg.UUID(uuid_str) if isinstance(uuid_str, str) else uuid_str
        except Exception:
            continue
        img_result = await db.execute(
            select(ItemImage).where(ItemImage.id == parsed, ItemImage.item_id == item_id)
        )
        img = img_result.scalar_one_or_none()
        if img:
            ext = _detect_ext(img.original_name)
            filepath = os.path.join(settings.uploads_dir, f"{uuid_str}.{ext}")
            if os.path.exists(filepath):
                os.remove(filepath)
            await db.delete(img)

    for entry in body.reorder:
        try:
            parsed = uuid_pkg.UUID(entry.uuid) if isinstance(entry.uuid, str) else entry.uuid
        except Exception:
            continue
        await db.execute(
            text(
                "UPDATE item_images SET sort_order = :sort_order WHERE id = :id AND item_id = :item_id"
            ),
            {"sort_order": entry.sort_order, "id": str(parsed), "item_id": item_id},
        )

    await db.commit()
    return None


def _detect_ext_and_mime(filename: str) -> tuple[str, str]:
    parts = filename.rsplit(".", 1)
    ext = parts[-1].lower() if len(parts) > 1 else "jpg"
    ext_map = {"jpg": "jpg", "jpeg": "jpg", "png": "png", "gif": "gif", "webp": "webp"}
    ext = ext_map.get(ext, "jpg")
    mime_map = {"png": "image/png", "gif": "image/gif", "webp": "image/webp"}
    mime = mime_map.get(ext, "image/jpeg")
    return ext, mime


def _detect_ext(filename: str) -> str:
    parts = filename.rsplit(".", 1)
    ext = parts[-1].lower() if len(parts) > 1 else "jpg"
    ext_map = {"jpg": "jpg", "jpeg": "jpg", "png": "png", "gif": "gif", "webp": "webp"}
    return ext_map.get(ext, "jpg")
