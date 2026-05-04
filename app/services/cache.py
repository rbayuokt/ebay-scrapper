import hashlib
import json
from datetime import datetime, timedelta
from typing import Any

from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.logging import get_logger
from app.db.models import CacheEntry

logger = get_logger(__name__)


def make_key(*parts: Any) -> str:
    """Stable cache key from arbitrary positional parts."""
    raw = json.dumps(parts, sort_keys=True, default=str)
    return hashlib.sha1(raw.encode()).hexdigest()


class Cache:
    """Thin async-SQLAlchemy-backed cache. TTL is per-entry."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.settings = get_settings()

    async def get(self, namespace: str, key: str) -> dict[str, Any] | None:
        if not self.settings.cache_enabled:
            return None
        stmt = select(CacheEntry).where(
            CacheEntry.namespace == namespace, CacheEntry.key == key
        )
        result = await self.session.execute(stmt)
        entry = result.scalar_one_or_none()
        if entry is None:
            return None
        if entry.expires_at < datetime.utcnow():
            await self.session.delete(entry)
            await self.session.commit()
            return None
        try:
            return json.loads(entry.payload)
        except json.JSONDecodeError:
            logger.warning("corrupt cache payload for %s/%s", namespace, key)
            return None

    async def set(
        self,
        namespace: str,
        key: str,
        value: BaseModel | dict[str, Any],
        ttl_seconds: int | None = None,
    ) -> None:
        if not self.settings.cache_enabled:
            return
        ttl = ttl_seconds or self.settings.cache_ttl_seconds
        payload = (
            value.model_dump_json() if isinstance(value, BaseModel) else json.dumps(value, default=str)
        )
        now = datetime.utcnow()

        existing = await self.session.get(CacheEntry, key)
        if existing:
            existing.namespace = namespace
            existing.payload = payload
            existing.created_at = now
            existing.expires_at = now + timedelta(seconds=ttl)
        else:
            self.session.add(
                CacheEntry(
                    key=key,
                    namespace=namespace,
                    payload=payload,
                    created_at=now,
                    expires_at=now + timedelta(seconds=ttl),
                )
            )
        await self.session.commit()

    async def purge_expired(self) -> int:
        stmt = delete(CacheEntry).where(CacheEntry.expires_at < datetime.utcnow())
        result = await self.session.execute(stmt)
        await self.session.commit()
        return result.rowcount or 0
