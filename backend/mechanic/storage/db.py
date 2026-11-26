"""Подключение к PostgreSQL: один движок и одна фабрика сессий на весь сервис.

Движок держит пул соединений. Сессия SQLAlchemy — короткая единица работы: она
берёт соединение из пула на время одной операции и возвращает его обратно.
"""

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool


class Database:
    """Движок и фабрика сессий. Создаётся один раз при старте сервиса."""

    def __init__(self, url: str, *, pooled: bool = True) -> None:
        # Без пула — для тестов: там каждый шаг идёт в своём event loop'е, а соединение
        # из пула привязано к тому loop'у, в котором открыто.
        self._engine: AsyncEngine = (
            create_async_engine(url, pool_pre_ping=True) if pooled else create_async_engine(url, poolclass=NullPool)
        )
        self._sessions = async_sessionmaker(self._engine, expire_on_commit=False)

    def session(self) -> AsyncSession:
        """Сессия на одну операцию: `async with database.session() as session`."""
        return self._sessions()

    async def dispose(self) -> None:
        await self._engine.dispose()
