"""Create the demo account for AUTH_MODE=dev (TDD §8).

    uv run python -m app.auth.demo_user

The account is `researcher@citeguard.local` with the password
`citeguard-demo`. Running it again changes nothing. It refuses to run when
the settings select production or Google login, because the password is public.
"""

import asyncio

from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.auth.passwords import hash_password_async
from app.db.models import User
from app.db.repositories import UserRepository
from app.db.url import database_url
from app.settings import Settings

DEMO_EMAIL = "researcher@citeguard.local"
DEMO_PASSWORD = "citeguard-demo"
DEMO_DISPLAY_NAME = "Demo Researcher"


class DemoUserRefusedError(RuntimeError):
    pass


async def ensure_demo_user(session: AsyncSession, settings: Settings) -> bool:
    """Create the demo account unless it exists. Returns whether it was created."""
    if settings.environment == "production" or settings.auth_mode != "dev":
        raise DemoUserRefusedError("The demo account exists only with AUTH_MODE=dev in development")
    users = UserRepository(session)
    if await users.get_by_email(DEMO_EMAIL) is not None:
        return False
    await users.add(
        User(
            email=DEMO_EMAIL,
            display_name=DEMO_DISPLAY_NAME,
            auth_provider="dev_local",
            password_hash=await hash_password_async(DEMO_PASSWORD),
        )
    )
    await session.commit()
    return True


async def _main() -> None:
    settings = Settings()
    engine = create_async_engine(database_url())
    try:
        async with AsyncSession(engine) as session:
            created = await ensure_demo_user(session, settings)
    finally:
        await engine.dispose()
    state = "created" if created else "already exists"
    print(f"Demo account {DEMO_EMAIL} {state}; the password is {DEMO_PASSWORD!r}.")


if __name__ == "__main__":
    asyncio.run(_main())
