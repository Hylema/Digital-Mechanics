"""Контракт ТЗ v6: чат привязан к проверке машины (session_id), подтверждение черновика, закрытие вкладки.

Чаты прототипа остаются в базе без session_id: в интерфейсе их нет, а расход их
ходов нужен для расчёта стоимости.

Версия: 0003
Предыдущая: 0002
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("chats", sa.Column("session_id", sa.Text(), nullable=True))
    op.add_column("chats", sa.Column("draft_confirmed", sa.Boolean(), server_default=sa.false(), nullable=False))
    op.add_column("chats", sa.Column("closed", sa.Boolean(), server_default=sa.false(), nullable=False))


def downgrade() -> None:
    op.drop_column("chats", "closed")
    op.drop_column("chats", "draft_confirmed")
    op.drop_column("chats", "session_id")
