"""bootstrap: pgvector, uuidv7 check, adk_sessions and lightrag schemas, lightrag role

TDD §6.3. Prepares the database for everything that follows:

- checks that the server is PostgreSQL 18 or later, because every primary key
  defaults to the built-in ``uuidv7()``;
- enables the ``vector`` extension in ``public``;
- creates the ``adk_sessions`` schema for ADK's ``DatabaseSessionService``;
- creates the ``citeguard_lightrag`` login role and the ``lightrag`` schema it
  owns. The role's default ``search_path`` is ``lightrag, public``, so
  LightRAG's tables land in its own schema while the ``vector`` type still
  resolves. The role gets no privilege on the application tables.

The role password comes from ``LIGHTRAG_DB_PASSWORD``. Running the migration
again with another value changes the password.

Roles belong to the whole PostgreSQL cluster, not to one database. The
downgrade therefore drops the role only when no other database still depends
on it, and leaves it in place otherwise.

Revision ID: 0001
Revises:
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from app.db.url import lightrag_password

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

LIGHTRAG_ROLE = "citeguard_lightrag"


def upgrade() -> None:
    op.execute(
        """
        DO $$
        BEGIN
            IF current_setting('server_version_num')::int < 180000 THEN
                RAISE EXCEPTION
                    'CiteGuard needs PostgreSQL 18 or later for uuidv7(); this server is %',
                    current_setting('server_version');
            END IF;
            PERFORM uuidv7();
        END
        $$
        """
    )

    op.execute("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public")
    op.execute("CREATE SCHEMA IF NOT EXISTS adk_sessions")

    # DDL takes no bind parameters, so the password travels through a
    # transaction-local setting and is quoted with format(%L) on the server.
    op.get_bind().execute(
        sa.text("SELECT set_config('citeguard.lightrag_password', :password, true)"),
        {"password": lightrag_password()},
    )
    op.execute(
        f"""
        DO $$
        DECLARE
            pw text := current_setting('citeguard.lightrag_password');
        BEGIN
            IF EXISTS (SELECT FROM pg_roles WHERE rolname = '{LIGHTRAG_ROLE}') THEN
                EXECUTE format('ALTER ROLE {LIGHTRAG_ROLE} WITH LOGIN PASSWORD %L', pw);
            ELSE
                EXECUTE format(
                    'CREATE ROLE {LIGHTRAG_ROLE} WITH LOGIN NOSUPERUSER NOCREATEDB '
                    'NOCREATEROLE NOINHERIT PASSWORD %L',
                    pw
                );
            END IF;
        END
        $$
        """
    )
    op.execute(f"ALTER ROLE {LIGHTRAG_ROLE} SET search_path = lightrag, public")
    op.execute(f"CREATE SCHEMA IF NOT EXISTS lightrag AUTHORIZATION {LIGHTRAG_ROLE}")


def downgrade() -> None:
    # CASCADE: the tables in these schemas belong to ADK and LightRAG, not to
    # Alembic, so they go with their schema.
    op.execute("DROP SCHEMA IF EXISTS lightrag CASCADE")
    op.execute("DROP SCHEMA IF EXISTS adk_sessions CASCADE")
    op.execute(
        f"""
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM pg_roles WHERE rolname = '{LIGHTRAG_ROLE}') THEN
                -- Objects and grants of the role in this database.
                DROP OWNED BY {LIGHTRAG_ROLE};
                BEGIN
                    DROP ROLE {LIGHTRAG_ROLE};
                EXCEPTION WHEN dependent_objects_still_exist THEN
                    RAISE NOTICE
                        'role {LIGHTRAG_ROLE} is still used by another database; keeping it';
                END;
            END IF;
        END
        $$
        """
    )
    op.execute("DROP EXTENSION IF EXISTS vector")
