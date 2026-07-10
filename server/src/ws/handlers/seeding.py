from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import SeedMeta
from src.seeding.engine import run_seed
from src.seeding.state import is_seeding_available
from src.ws.error import WsError

SERVER_INFO = {
    "serverVersion": "v0.1.0",
    "apiVersion": "v0.1.0",
    "seeding": None,
}


async def handle_get_info(
    data: dict, user: object | None, db: AsyncSession, **kwargs: object
):
    if not is_seeding_available():
        return dict(SERVER_INFO)

    result = await db.execute(select(SeedMeta).where(SeedMeta.id == 1))
    meta = result.scalar_one_or_none()
    if meta is None:
        meta = SeedMeta(id=1)
        db.add(meta)
        await db.commit()

    seeding = "enabled" if meta.seeded_at is not None else "prompt"
    return {"serverVersion": "v0.1.0", "apiVersion": "v0.1.0", "seeding": seeding}


async def handle_seed(
    data: dict, user: object | None, db: AsyncSession, **kwargs: object
):
    if not is_seeding_available():
        raise WsError(400, "Seeding is disabled")

    try:
        await run_seed(db)
        await _set_seeded_at(db)
        return {"message": "Seeding successful"}
    except Exception as e:
        await db.rollback()
        raise WsError(500, f"Seeding failed: {e}") from e


async def handle_decline_seed(
    data: dict, user: object | None, db: AsyncSession, **kwargs: object
):
    if not is_seeding_available():
        raise WsError(400, "Seeding is disabled")

    await _set_seeded_at(db)
    return {"message": "Seeding declined"}


async def _set_seeded_at(db: AsyncSession) -> None:
    result = await db.execute(select(SeedMeta).where(SeedMeta.id == 1))
    meta = result.scalar_one_or_none()
    if meta is None:
        meta = SeedMeta(id=1)
    meta.seeded_at = datetime.now(UTC)
    db.add(meta)
    await db.commit()
