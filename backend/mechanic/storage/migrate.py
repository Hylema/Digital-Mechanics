"""Применение миграций базы (Alembic).

Миграции — пронумерованные файлы в `backend/migrations/versions`. Применённые
версии база помнит в таблице `alembic_version`; при старте сервиса накатываются
только новые, по порядку. Вручную: `.venv/bin/alembic upgrade head` из `backend`.
"""

from alembic import command
from alembic.config import Config

from mechanic.settings import BACKEND_DIR


def alembic_config(database_url: str) -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    # В строке подключения может быть «%»: для configparser его надо удвоить.
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    return config


def upgrade_to_latest(database_url: str) -> None:
    """Довести схему базы до последней версии. Блокирующий вызов."""
    command.upgrade(alembic_config(database_url), "head")
