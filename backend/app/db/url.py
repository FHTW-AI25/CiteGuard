"""Connection settings for PostgreSQL.

These read the environment directly. They move into the application settings
once those exist (W1-08), so that there is one place for configuration.
"""

import os

from sqlalchemy.engine import URL, make_url

# Development fallbacks, matching docker-compose.yml. They are for local use
# only; every deployed container sets DATABASE_URL and LIGHTRAG_DB_PASSWORD.
_DEV_PASSWORD = "citeguard_dev"
_DEV_HOST_PORT = 15432
_DEV_LIGHTRAG_PASSWORD = "citeguard_lightrag_dev"


def database_url() -> URL:
    """Return the async URL of the application database.

    ``DATABASE_URL`` wins when set. Otherwise the URL points at the compose
    PostgreSQL as published on the host (``127.0.0.1:POSTGRES_HOST_PORT``).
    """
    explicit = os.environ.get("DATABASE_URL")
    if explicit:
        return make_url(explicit)
    return URL.create(
        "postgresql+asyncpg",
        username="citeguard",
        password=os.environ.get("POSTGRES_PASSWORD") or _DEV_PASSWORD,
        host="127.0.0.1",
        port=int(os.environ.get("POSTGRES_HOST_PORT") or _DEV_HOST_PORT),
        database="citeguard",
    )


def lightrag_password() -> str:
    """Return the password of the ``citeguard_lightrag`` role."""
    return os.environ.get("LIGHTRAG_DB_PASSWORD") or _DEV_LIGHTRAG_PASSWORD
