import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Optional

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from reconciliation.core.config import settings

class Database:
    _instance: Optional["Database"] = None
    _lock = asyncio.Lock()

    engine: AsyncEngine
    session_factory: async_sessionmaker[AsyncSession]

    @classmethod
    async def get_instance(cls, db_url: str) -> "Database":

        if cls._instance is None:
            async with cls._lock:
                # Double-check locking
                if cls._instance is None:
                    if not db_url:
                        raise ValueError("Database URL is required.")

                    instance = cls()

                    print("Initializing Async SQLAlchemy Engine...")

                    instance.engine = create_async_engine(
                        db_url,
                        pool_size=5,
                        max_overflow=10,
                        echo=False,
                    )

                    instance.session_factory = async_sessionmaker(
                        bind=instance.engine,
                        autoflush=False,
                        expire_on_commit=False,
                        class_=AsyncSession,
                    )

                    cls._instance = instance

        return cls._instance

    @classmethod
    async def disconnect(cls) -> None:

        async with cls._lock:
            if cls._instance is not None:
                print("Disposing Async SQLAlchemy Engine...")

                await cls._instance.engine.dispose()
                cls._instance = None

    async def ping(self) -> bool:
        """Verify the database connection is alive."""
        try:
            async with self.engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
            return True
        except Exception:
            return False

    def get_session(self) -> AsyncSession:
        """Creates a new AsyncSession from the session factory."""
        return self.session_factory()


# Database dependency / accessor
async def get_conection(db_url: str) -> Database:
    """Initialize the database if necessary and return the Database instance."""
    return await Database.get_instance(db_url)


async def get_db():
    return await get_conection(settings.ASYNC_DATABASE_URL)


# Session context manager
@asynccontextmanager
async def get_db_session(db_url: str) -> AsyncGenerator[AsyncSession, None]:
    """Async context manager for safely managing database sessions."""
    db = await Database.get_instance(db_url)
    session = db.get_session()
    try:
        yield session
        await session.commit()
    except Exception:
        await session.rollback()
        raise
    finally:
        await session.close()