"""Database configuration and session management - Async SQLAlchemy."""

from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase

from .config import settings


# Convert PostgreSQL sync URL to async URL
def get_async_db_url(db_url: str) -> str:
    """Convert PostgreSQL sync database URL to async URL."""
    if db_url.startswith("postgresql://"):
        return db_url.replace("postgresql://", "postgresql+asyncpg://", 1)
    elif db_url.startswith("postgresql+psycopg2://"):
        return db_url.replace("postgresql+psycopg2://", "postgresql+asyncpg://", 1)
    elif db_url.startswith("postgresql+asyncpg://"):
        return db_url
    else:
        # Default: assume PostgreSQL and add asyncpg driver
        return (
            db_url.replace("://", "+asyncpg://", 1)
            if "://" in db_url
            else f"postgresql+asyncpg://{db_url}"
        )


async_db_url = get_async_db_url(settings.app_db_url)

# Create async engine for PostgreSQL
engine = create_async_engine(
    async_db_url,
    # Connection pool configuration optimized for PostgreSQL
    pool_size=20,
    max_overflow=40,
    pool_timeout=30,
    pool_recycle=1800,  # Recycle connections every 30 mins to avoid stale links
    pool_pre_ping=True,  # Check connection liveness before using
    echo=False,  # Set to True for SQL query logging
)

# Create async session factory
AsyncSessionLocal = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autocommit=False,
    autoflush=False,
)


class Base(DeclarativeBase):
    """Base class for all database models."""

    pass


async def get_db() -> AsyncSession:
    """
    Dependency to get async database session.

    Usage in FastAPI:
        @router.get("/items")
        async def get_items(db: AsyncSession = Depends(get_db)):
            result = await db.execute(select(Item))
            return result.scalars().all()
    """
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


# For backward compatibility during migration
# Keep sync engine and session for code that hasn't been migrated yet
from sqlalchemy import create_engine as create_sync_engine
from sqlalchemy.orm import sessionmaker as create_sync_sessionmaker

sync_engine = create_sync_engine(
    settings.app_db_url,
    # Connection pool configuration optimized for PostgreSQL
    pool_size=50,
    max_overflow=100,
    pool_timeout=30,
    pool_recycle=1800,
    pool_pre_ping=True,
)

SessionLocal = create_sync_sessionmaker(autocommit=False, autoflush=False, bind=sync_engine)


def get_db_sync():
    """Sync database session for backward compatibility during migration."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
