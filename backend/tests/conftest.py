"""Общее для тестов: временная база PostgreSQL со схемой из миграций.

База создаётся на время прогона рядом с рабочей (тот же сервер, отдельное имя) и
удаляется после. Если PostgreSQL недоступен, тесты с базой пропускаются.
"""

import os
from collections.abc import Iterator
from uuid import uuid4

import psycopg
import pytest
from sqlalchemy import make_url

from mechanic.settings import Settings
from mechanic.storage.migrate import upgrade_to_latest

TABLES = "reports, turn_stats, chat_events, chat_sources, chats"


def _server_url() -> str:
    return os.environ.get("DATABASE_URL") or Settings.model_fields["database_url"].default


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    """Строка подключения к временной базе со всеми миграциями."""
    server = make_url(_server_url())
    name = f"mechanic_test_{uuid4().hex[:8]}"
    admin = server.set(drivername="postgresql").render_as_string(hide_password=False)
    try:
        connection = psycopg.connect(admin, autocommit=True, connect_timeout=3)
    except psycopg.OperationalError as error:
        pytest.skip(f"PostgreSQL недоступен: {error}")
    with connection:
        connection.execute(f'CREATE DATABASE "{name}"')
        url = server.set(database=name).render_as_string(hide_password=False)
        try:
            upgrade_to_latest(url)
            yield url
        finally:
            connection.execute(f'DROP DATABASE "{name}" WITH (FORCE)')


@pytest.fixture
def clean_database_url(database_url: str) -> str:
    """Та же база, но с пустыми таблицами: тесты не видят данных друг друга."""
    plain = make_url(database_url).set(drivername="postgresql").render_as_string(hide_password=False)
    with psycopg.connect(plain, autocommit=True) as connection:
        connection.execute(f"TRUNCATE {TABLES} RESTART IDENTITY")
    return database_url
