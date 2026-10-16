"""Alembic environment. The URL comes from `-x url=...` (tests) or POSTGRES_* variables."""

from alembic import context
from sqlalchemy import create_engine, pool

from freight_exceptions.settings import DbSettings

config = context.config


def _url() -> str:
    return context.get_x_argument(as_dictionary=True).get("url") or (
        DbSettings.from_env().sqlalchemy_url
    )


def run_migrations_offline() -> None:
    context.configure(url=_url(), literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(_url(), poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
