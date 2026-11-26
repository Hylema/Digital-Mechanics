"""Чаты, выданные в них страницы руководств и расход ходов агента.

Версия: 0001
Предыдущая: нет
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "chats",
        sa.Column("chat_id", sa.Text(), primary_key=True),
        sa.Column("vehicle_id", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("turns", sa.Integer(), nullable=False),
        sa.Column("draft", postgresql.JSONB(), nullable=True),
        sa.Column("ticket_number", sa.Text(), nullable=True),
    )
    op.create_table(
        "chat_sources",
        sa.Column("chat_id", sa.Text(), sa.ForeignKey("chats.chat_id", ondelete="CASCADE"), primary_key=True),
        sa.Column("document", sa.Text(), primary_key=True),
        sa.Column("page", sa.Integer(), primary_key=True),
    )
    op.create_table(
        "turn_stats",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("chat_id", sa.Text(), sa.ForeignKey("chats.chat_id", ondelete="CASCADE"), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("outcome", sa.Text(), nullable=False),
        sa.Column("model_calls", sa.Integer(), nullable=False),
        sa.Column("tool_calls", sa.Integer(), nullable=False),
        sa.Column("tool_errors", sa.Integer(), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=False),
        sa.Column("cache_read_tokens", sa.Integer(), nullable=False),
        sa.Column("output_tokens", sa.Integer(), nullable=False),
    )
    op.create_index("ix_turn_stats_chat_id", "turn_stats", ["chat_id"])


def downgrade() -> None:
    op.drop_index("ix_turn_stats_chat_id", table_name="turn_stats")
    op.drop_table("turn_stats")
    op.drop_table("chat_sources")
    op.drop_table("chats")
