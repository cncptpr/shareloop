import base64
import binascii
import os
import uuid as uuid_mod

from sqlalchemy import exists, select
from sqlalchemy import func as sa_func
from sqlalchemy.ext.asyncio import AsyncSession

from src.config import settings
from src.db.models import Follow, Item, ItemImage, Profile, RentRequest, User, UserRating
from src.models.openapi import (
    ItemOverview,
    Person,
    UpdateUserProfileRequest,
    UploadItemImageRequest,
    UploadItemImageResponse,
    UserProfile,
    UserRatingDetail,
)
from src.ws.error import WsError


async def handle_get_user_profile(
    data: dict, user: User | None, db: AsyncSession
):
    user_id = data["user_id"]

    result = await db.execute(
        select(
            User.id,
            User.last_online_at,
            User.created_at,
            Profile.name,
            Profile.bio,
            Profile.avatar_uuid,
        )
        .select_from(User)
        .outerjoin(Profile, Profile.id == User.id)
        .where(User.id == user_id)
    )
    row = result.one_or_none()
    if row is None:
        raise WsError(404, "User not found")

    item_count_result = await db.execute(
        select(sa_func.count(Item.id)).where(Item.author_id == user_id)
    )
    item_count = item_count_result.scalar() or 0

    rating_count_result = await db.execute(
        select(sa_func.count(UserRating.id)).where(UserRating.reviewee_id == user_id)
    )
    rating_count = rating_count_result.scalar() or 0

    avg_rating_result = await db.execute(
        select(
            sa_func.avg(
                (
                    UserRating.friendliness
                    + UserRating.punctuality
                    + UserRating.reliability
                    + sa_func.coalesce(UserRating.communication, UserRating.careful_handling)
                )
                / 4.0
            )
        ).where(UserRating.reviewee_id == user_id)
    )
    avg_rating = avg_rating_result.scalar_one_or_none()

    share_count_result = await db.execute(
        select(sa_func.count(RentRequest.id)).where(
            RentRequest.requester_id == user_id,
            RentRequest.borrow_confirmed_at.isnot(None),
            RentRequest.returned_at.isnot(None),
        )
    )
    share_count = share_count_result.scalar() or 0

    follower_count_result = await db.execute(
        select(sa_func.count(Follow.followed_id)).where(Follow.followed_id == user_id)
    )
    follower_count = follower_count_result.scalar() or 0

    is_followed = None
    if user is not None:
        is_followed_result = await db.execute(
            select(
                exists(
                    select(Follow).where(
                        Follow.follower_id == user.id,
                        Follow.followed_id == user_id,
                    )
                )
            )
        )
        is_followed = is_followed_result.scalar() or False

    return UserProfile(
        id=row.id,
        name=row.name or "",
        bio=row.bio,
        rating=avg_rating,
        created_at=row.created_at,
        last_online_at=row.last_online_at,
        item_count=item_count,
        rating_count=rating_count,
        share_count=share_count,
        avatar_uuid=str(row.avatar_uuid) if row.avatar_uuid else None,
        follower_count=follower_count,
        is_followed=is_followed,
    ).model_dump(mode="json", by_alias=True)


async def handle_update_user_profile(
    data: dict, user: User | None, db: AsyncSession
):
    from src.dependencies import require_user

    auth_user = require_user(user)
    user_id = data["user_id"]
    if user_id != auth_user.id:
        raise WsError(403, "Forbidden")

    body = UpdateUserProfileRequest(**data)
    profile = await db.get(Profile, user_id)
    if profile is None:
        profile = Profile(id=user_id, name=body.name or "")
        db.add(profile)
    if body.name is not None:
        profile.name = body.name
    if body.bio is not None:
        profile.bio = body.bio
    await db.commit()
    await db.refresh(profile)

    return await handle_get_user_profile(data, user, db)


async def handle_get_user_items(
    data: dict, user: User | None, db: AsyncSession
):
    user_id = data["user_id"]
    result = await db.execute(select(User).where(User.id == user_id))
    if result.scalar_one_or_none() is None:
        raise WsError(404, "User not found")

    first_image = (
        select(ItemImage.id)
        .where(ItemImage.item_id == Item.id)
        .order_by(ItemImage.sort_order, ItemImage.created_at)
        .limit(1)
        .correlate(Item)
        .scalar_subquery()
    )

    stmt = (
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
            first_image.label("first_image_uuid"),
        )
        .select_from(Item)
        .join(Profile, Profile.id == Item.author_id)
        .where(Item.author_id == user_id)
        .order_by(Item.created_at.desc())
    )
    rows = (await db.execute(stmt)).all()
    return [
        ItemOverview(
            id=row.id,
            title=row.title,
            description=row.description,
            author=Person(id=row.author_id, name=row.author_name),
            city=row.city,
            postal_code=row.postal_code,
            score=row.score,
            image_uuid=str(row.first_image_uuid) if row.first_image_uuid else None,
            category=row.category,
            price_per_day=row.price_per_day,
        ).model_dump(mode="json", by_alias=True)
        for row in rows
    ]


async def handle_get_user_ratings(
    data: dict, user: User | None, db: AsyncSession
):
    user_id = data["user_id"]
    result = await db.execute(select(User).where(User.id == user_id))
    if result.scalar_one_or_none() is None:
        raise WsError(404, "User not found")

    rating_result = await db.execute(
        select(UserRating, Profile)
        .join(Profile, Profile.id == UserRating.reviewer_id)
        .where(UserRating.reviewee_id == user_id)
        .order_by(UserRating.created_at.desc())
    )
    rows = rating_result.all()
    return [
        UserRatingDetail(
            id=rating.id,
            reviewer=Person(id=reviewer.id, name=reviewer.name),
            friendliness=rating.friendliness,
            punctuality=rating.punctuality,
            reliability=rating.reliability,
            communication=rating.communication,
            careful_handling=rating.careful_handling,
            comment=rating.comment,
            created_at=rating.created_at,
        ).model_dump(mode="json", by_alias=True)
        for rating, reviewer in rows
    ]


async def handle_follow_user(
    data: dict, user: User | None, db: AsyncSession
):
    from src.dependencies import require_user

    auth_user = require_user(user)
    user_id = data["user_id"]

    if user_id == auth_user.id:
        raise WsError(400, "Cannot follow yourself")

    target_exists = await db.execute(
        select(exists(select(User).where(User.id == user_id)))
    )
    if not target_exists.scalar():
        raise WsError(404, "User not found")

    already_following = await db.execute(
        select(
            exists(
                select(Follow).where(
                    Follow.follower_id == auth_user.id,
                    Follow.followed_id == user_id,
                )
            )
        )
    )
    if already_following.scalar():
        raise WsError(409, "Already following")

    db.add(Follow(follower_id=auth_user.id, followed_id=user_id))
    await db.commit()
    return None


async def handle_unfollow_user(
    data: dict, user: User | None, db: AsyncSession
):
    from src.dependencies import require_user

    auth_user = require_user(user)
    user_id = data["user_id"]

    result = await db.execute(
        select(Follow).where(
            Follow.follower_id == auth_user.id,
            Follow.followed_id == user_id,
        )
    )
    follow = result.scalar_one_or_none()
    if follow is None:
        raise WsError(404, "Not following")

    await db.delete(follow)
    await db.commit()
    return None


def _detect_ext_mime(filename: str):
    parts = filename.rsplit(".", 1)
    ext = parts[-1].lower() if len(parts) > 1 else ""
    mapping = {"jpg": "jpg", "jpeg": "jpg", "png": "png", "gif": "gif", "webp": "webp"}
    ext = mapping.get(ext, "jpg")
    mime = {"png": "image/png", "gif": "image/gif", "webp": "image/webp"}.get(ext, "image/jpeg")
    return ext, mime


async def handle_upload_avatar(
    data: dict, user: User | None, db: AsyncSession
):
    from src.dependencies import require_user

    auth_user = require_user(user)
    user_id = data["user_id"]

    if user_id != auth_user.id:
        raise WsError(403, "Forbidden")

    profile = await db.get(Profile, user_id)
    if profile is None:
        raise WsError(404, "Profile not found")

    if profile.avatar_uuid is not None:
        if os.path.isdir(settings.uploads_dir):
            for fname in os.listdir(settings.uploads_dir):
                if fname.startswith(str(profile.avatar_uuid)):
                    os.remove(os.path.join(settings.uploads_dir, fname))
                    break

    body = UploadItemImageRequest(**data)
    if len(body.data) > 5 * 1024 * 1024:
        raise WsError(413, "File too large")
    try:
        raw = base64.b64decode(body.data)
    except (ValueError, binascii.Error):
        raise WsError(400, "Invalid image data") from None

    ext = _detect_ext_mime(body.filename)[0]
    image_uuid = uuid_mod.uuid4()
    dest = os.path.join(settings.uploads_dir, f"{image_uuid}.{ext}")
    os.makedirs(settings.uploads_dir, exist_ok=True)
    with open(dest, "wb") as f:
        f.write(raw)

    profile.avatar_uuid = image_uuid
    await db.commit()

    return UploadItemImageResponse(uuid=str(image_uuid)).model_dump(mode="json", by_alias=True)


async def handle_delete_avatar(
    data: dict, user: User | None, db: AsyncSession
):
    from src.dependencies import require_user

    auth_user = require_user(user)
    user_id = data["user_id"]

    if user_id != auth_user.id:
        raise WsError(403, "Forbidden")

    profile = await db.get(Profile, user_id)
    if profile is None:
        raise WsError(404, "Profile not found")

    if profile.avatar_uuid is not None and os.path.isdir(settings.uploads_dir):
        for fname in os.listdir(settings.uploads_dir):
            if fname.startswith(str(profile.avatar_uuid)):
                os.remove(os.path.join(settings.uploads_dir, fname))
                break
        profile.avatar_uuid = None
        await db.commit()

    return None
