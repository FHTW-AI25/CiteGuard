"""The async engine and the per-request session.

The engine is created when the application starts, not when this module is
imported, so that it belongs to the event loop that serves the requests.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, Request
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.url import database_url


@asynccontextmanager
async def database_lifespan(app: FastAPI) -> AsyncIterator[None]:
    # Connections are opened on first use, so the API starts without PostgreSQL
    # and only the routes that need the database fail.
    engine = create_async_engine(database_url(), pool_pre_ping=True)
    app.state.sessionmaker = async_sessionmaker(engine, expire_on_commit=False)
    try:
        yield
    finally:
        await engine.dispose()


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    """A session per request. Routes commit explicitly; anything else is rolled back."""
    sessionmaker: async_sessionmaker[AsyncSession] = request.app.state.sessionmaker
    async with sessionmaker() as session:
        yield session


Session = Annotated[AsyncSession, Depends(get_session)]
