from collections.abc import AsyncIterator

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import SessionLocal
from app.services.ebay_service import EbayService


async def get_db_session() -> AsyncIterator[AsyncSession]:
    async with SessionLocal() as session:
        yield session


async def get_ebay_service(
    session: AsyncSession = Depends(get_db_session),
) -> EbayService:
    return EbayService(session)
