from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker

from backend.core.config import DATABASE_URL

_engine = None
_session_factory = None


def _build_url(raw: str) -> str:
    for prefix in ("mysql+pymysql://", "mysql+mysqlconnector://", "mysql://"):
        if raw.startswith(prefix):
            return "mysql+aiomysql://" + raw[len(prefix):]
    return raw
# The code _build_url is unneccessary since we have the format that is required


def get_engine():
    global _engine
    if _engine is None:
        _engine = create_async_engine(
            _build_url(DATABASE_URL),
            pool_size=10,
            max_overflow=20,
            pool_pre_ping=True,
            pool_recycle=3600,
            echo=False,
        )
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    global _session_factory
    if _session_factory is None:
        _session_factory = async_sessionmaker(get_engine(), expire_on_commit=False)
    return _session_factory
