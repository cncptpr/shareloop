from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.auth.password import hash_password, verify_password
from src.auth.tokens import generate_token_pair, hash_token
from src.db.models import Profile, Session, User
from src.db.models import Session as SessionModel
from src.dependencies import require_user
from src.models.openapi import LoginResult, RegisterRequest
from src.ws.error import WsError

ACCESS_TOKEN_LIFETIME = timedelta(hours=1)
REFRESH_TOKEN_LIFETIME = timedelta(days=30)


async def handle_register(
    data: dict, user: object | None, db: AsyncSession, **kwargs: object
):
    body = RegisterRequest(**data)
    result = await db.execute(select(User).where(User.email == body.email))
    if result.scalar_one_or_none() is not None:
        raise WsError(409, "Email already registered")

    user = User(
        email=body.email,
        password_hash=hash_password(body.password),
    )
    db.add(user)
    await db.flush()

    profile = Profile(
        id=user.id,
        name=body.name,
    )
    db.add(profile)
    await db.flush()

    (access_token, access_hash), (refresh_token, refresh_hash) = generate_token_pair()
    now = datetime.now(UTC)
    access_expiry = now + ACCESS_TOKEN_LIFETIME
    refresh_expiry = now + REFRESH_TOKEN_LIFETIME

    session = Session(
        user_id=user.id,
        token_hash=access_hash,
        expires_at=access_expiry,
        refresh_token_hash=refresh_hash,
        refresh_expires_at=refresh_expiry,
    )
    db.add(session)
    await db.commit()

    return LoginResult(
        user={"id": user.id, "email": user.email, "lastOnlineAt": user.last_online_at.isoformat(), "createdAt": user.created_at.isoformat()},
        access_token=access_token,
        refresh_token=refresh_token,
        access_expires_at=access_expiry,
        refresh_expires_at=refresh_expiry,
    ).model_dump(mode="json", by_alias=True)


async def handle_login(
    data: dict, user: object | None, db: AsyncSession, **kwargs: object
):
    email = data.get("email", "")
    password = data.get("password", "")

    result = await db.execute(select(User).where(User.email == email))
    user_record = result.scalar_one_or_none()
    if user_record is None or not verify_password(password, user_record.password_hash):
        raise WsError(401, "Invalid credentials")

    (access_token, access_hash), (refresh_token, refresh_hash) = generate_token_pair()
    now = datetime.now(UTC)
    access_expiry = now + ACCESS_TOKEN_LIFETIME
    refresh_expiry = now + REFRESH_TOKEN_LIFETIME

    session = Session(
        user_id=user_record.id,
        token_hash=access_hash,
        expires_at=access_expiry,
        refresh_token_hash=refresh_hash,
        refresh_expires_at=refresh_expiry,
    )
    db.add(session)
    user_record.last_online_at = now
    await db.commit()

    return LoginResult(
        user={"id": user_record.id, "email": user_record.email, "lastOnlineAt": user_record.last_online_at.isoformat(), "createdAt": user_record.created_at.isoformat()},
        access_token=access_token,
        refresh_token=refresh_token,
        access_expires_at=access_expiry,
        refresh_expires_at=refresh_expiry,
    ).model_dump(mode="json", by_alias=True)


async def handle_refresh(
    data: dict, user: object | None, db: AsyncSession, **kwargs: object
):
    refresh_token_value = data.get("refresh_token", "")
    refresh_hash = hash_token(refresh_token_value)
    result = await db.execute(
        select(Session).where(
            Session.refresh_token_hash == refresh_hash,
            Session.refresh_expires_at > datetime.now(UTC),
        )
    )
    session = result.scalar_one_or_none()
    if session is None:
        raise WsError(401, "Invalid refresh token")

    result = await db.execute(select(User).where(User.id == session.user_id))
    user_record = result.scalar_one_or_none()
    if user_record is None:
        raise WsError(401, "User not found")

    (new_access_token, new_access_hash), (new_refresh_token, new_refresh_hash) = (
        generate_token_pair()
    )
    now = datetime.now(UTC)
    access_expiry = now + ACCESS_TOKEN_LIFETIME
    refresh_expiry = now + REFRESH_TOKEN_LIFETIME

    session.token_hash = new_access_hash
    session.expires_at = access_expiry
    session.refresh_token_hash = new_refresh_hash
    session.refresh_expires_at = refresh_expiry
    await db.commit()

    return LoginResult(
        user={"id": user_record.id, "email": user_record.email, "lastOnlineAt": user_record.last_online_at.isoformat(), "createdAt": user_record.created_at.isoformat()},
        access_token=new_access_token,
        refresh_token=new_refresh_token,
        access_expires_at=access_expiry,
        refresh_expires_at=refresh_expiry,
    ).model_dump(mode="json", by_alias=True)


async def handle_verify(
    data: dict, user: object | None, db: AsyncSession, **kwargs: object
):
    auth_user = require_user(user)
    return {
        "id": auth_user.id,
        "email": auth_user.email,
        "lastOnlineAt": auth_user.last_online_at.isoformat(),
        "createdAt": auth_user.created_at.isoformat(),
    }


async def handle_logout(
    data: dict, user: object | None, db: AsyncSession, **kwargs: object
):
    auth_user = require_user(user)
    token_hash_value = kwargs.get("token_hash")
    if token_hash_value:
        result = await db.execute(
            select(SessionModel).where(
                SessionModel.token_hash == token_hash_value,
                SessionModel.user_id == auth_user.id,
            )
        )
        session = result.scalar_one_or_none()
        if session:
            await db.delete(session)
            await db.commit()
    return None
