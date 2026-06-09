from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from backend.core.config import CHAT_DB_URL

_engine = None
_session_factory = None


def get_chat_engine():
    global _engine
    if _engine is None:
        _engine = create_async_engine(CHAT_DB_URL, pool_pre_ping=True)
    return _engine


def get_chat_session_factory() -> async_sessionmaker[AsyncSession]:
    global _session_factory
    if _session_factory is None:
        _session_factory = async_sessionmaker(
            get_chat_engine(), expire_on_commit=False
        )
    return _session_factory
