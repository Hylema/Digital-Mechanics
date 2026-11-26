"""История чатов: проверка, которую разбирает чат, и лента событий чата.

Чаты, созданные раньше, остаются без проверки (NULL) и без ленты: их расход ходов
нужен для расчёта стоимости, а открыть их в интерфейсе нельзя.

Версия: 0002
Предыдущая: 0001
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("chats", sa.Column("check_result", postgresql.JSONB(), nullable=True))
    op.create_index("ix_chats_vehicle_id", "chats", ["vehicle_id"])
    op.create_table(
        "chat_events",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("chat_id", sa.Text(), sa.ForeignKey("chats.chat_id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("event", postgresql.JSONB(), nullable=False),
    )
    op.create_index("ix_chat_events_chat_id", "chat_events", ["chat_id", "id"])


def downgrade() -> None:
    op.drop_index("ix_chat_events_chat_id", table_name="chat_events")
    op.drop_table("chat_events")
    op.drop_index("ix_chats_vehicle_id", table_name="chats")
    op.drop_column("chats", "check_result")
