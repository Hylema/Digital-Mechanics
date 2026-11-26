"""Окружение Alembic: откуда брать строку подключения и описание таблиц."""

from alembic import context
from sqlalchemy import create_engine

from mechanic.settings import Settings
from mechanic.storage.models import Base

target_metadata = Base.metadata


def database_url() -> str:
    """Строка подключения: переданная сервисом или из настроек (.env)."""
    return context.config.get_main_option("sqlalchemy.url") or Settings().database_url


def run_offline() -> None:
    """Режим --sql: печатает SQL миграций, к базе не подключается."""
    context.configure(url=database_url(), target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_online() -> None:
    engine = create_engine(database_url())
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    run_offline()
else:
    run_online()
