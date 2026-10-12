"""Alembic environment configuration."""
from logging.config import fileConfig

from sqlalchemy import pool
from sqlalchemy.ext.asyncio import create_async_engine
from alembic import context

# wi_ingestion (via alembic.ini's prepend_sys_path) and the installed
# wi-data-access/demo dependencies are both importable without extra path
# setup.
from wi_data_access.config import get_settings
from wi_data_access.models import Base  # noqa: F401 - populates Base.metadata

# DemoRecommendationCache/DemoAnswerCache live in demo/, not
# wi_data_access/models/, since 2026-10-12 - wi_data_access.models no
# longer imports them as a side effect, so without this explicit import
# Base.metadata would stop knowing about demo_recommendation_cache/
# demo_answer_cache, and a future `alembic revision --autogenerate` would
# think those tables are unmanaged and should be dropped.
import demo.wi_data_access_demo.models.demo_cache  # noqa: F401 - populates Base.metadata

# Alembic Config
config = context.config

# Interpret the config file for Python logging
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Target metadata
target_metadata = Base.metadata

# Get settings
settings = get_settings()


def get_url() -> str:
    return settings.database.url_sync


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode."""
    url = get_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection):
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        compare_server_default=True,
    )

    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online() -> None:
    """Run migrations in 'online' mode."""
    connectable = create_async_engine(
        get_url().replace("postgresql+psycopg2", "postgresql+asyncpg"),
        poolclass=pool.NullPool,
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    import asyncio
    asyncio.run(run_migrations_online())