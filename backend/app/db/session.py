from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from backend.app.core.config import get_settings

_rw_engine: AsyncEngine | None = None
_rw_session_factory: async_sessionmaker[AsyncSession] | None = None


def get_rw_engine() -> AsyncEngine:
    """Return the singleton async MySQL RW engine for FastAPI Gateway transactions."""
    global _rw_engine
    if _rw_engine is None:
        settings = get_settings()
        _rw_engine = create_async_engine(
            settings.mysql_rw_dsn,
            pool_pre_ping=True,
            pool_recycle=1800,
            pool_size=10,
            max_overflow=10,
        )
    return _rw_engine


def get_rw_session_factory() -> async_sessionmaker[AsyncSession]:
    """Return the singleton async session maker bound to the RW engine."""
    global _rw_session_factory
    if _rw_session_factory is None:
        _rw_session_factory = async_sessionmaker(
            bind=get_rw_engine(),
            class_=AsyncSession,
            expire_on_commit=False,
        )
    return _rw_session_factory


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency yielding an async RW database session."""
    factory = get_rw_session_factory()
    async with factory() as session:
        yield session


async def close_rw_engine() -> None:
    """Dispose the RW engine during application shutdown."""
    global _rw_engine, _rw_session_factory
    if _rw_engine is not None:
        await _rw_engine.dispose()
        _rw_engine = None
        _rw_session_factory = None
