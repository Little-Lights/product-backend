"""learn games

Adds the Learn > Games catalogue, play sessions, answer events and per-user
learn settings. Coin tables are not changed. Downgrade drops only these new
tables, so stars already added to the coin jar stay.

Revision ID: c5e2a7d91f04
Revises: b2d8f1c40e57
Create Date: 2026-12-30
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c5e2a7d91f04"
down_revision: Union[str, Sequence[str], None] = "b2d8f1c40e57"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLES = (
    "answer_events",
    "play_sessions",
    "child_game_progress",
    "learn_game_stops",
    "learn_games",
    "game_topics",
    "learn_settings",
)


def _inspector() -> sa.engine.reflection.Inspector:
    return sa.inspect(op.get_bind())


def upgrade() -> None:
    inspector = _inspector()
    have = set(inspector.get_table_names())
    if "game_topics" not in have:
        op.create_table(
            "game_topics",
            sa.Column("slug", sa.String(80), primary_key=True),
            sa.Column("name", sa.String(120), nullable=False),
            sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("icon_url", sa.String(255), nullable=True),
        )
    if "learn_games" not in have:
        op.create_table(
            "learn_games",
            sa.Column("slug", sa.String(80), primary_key=True),
            sa.Column("topic_slug", sa.String(80), sa.ForeignKey("game_topics.slug"), nullable=False),
            sa.Column("name", sa.String(120), nullable=False),
            sa.Column("short_description", sa.String(200), nullable=False, server_default=""),
            sa.Column("kind", sa.String(20), nullable=False),
            sa.Column("tile_url", sa.String(255), nullable=True),
            sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("min_age", sa.Integer(), nullable=True),
            sa.Column("max_age", sa.Integer(), nullable=True),
            sa.Column("status", sa.String(20), nullable=False, server_default="coming_soon"),
            sa.Column("uses_lessons", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("is_path", sa.Boolean(), nullable=False, server_default=sa.false()),
        )
        op.create_index("ix_learn_games_topic_slug", "learn_games", ["topic_slug"])
    if "learn_game_stops" not in have:
        op.create_table(
            "learn_game_stops",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("game_slug", sa.String(80), sa.ForeignKey("learn_games.slug", ondelete="CASCADE"), nullable=False),
            sa.Column("index", sa.Integer(), nullable=False),
            sa.Column("slug", sa.String(80), nullable=False),
            sa.Column("title", sa.String(120), nullable=False),
            sa.Column("parent_description", sa.String(240), nullable=False, server_default=""),
            sa.Column("levels", sa.Integer(), nullable=False, server_default="3"),
            sa.Column("rules", sa.JSON(), nullable=False),
            sa.UniqueConstraint("game_slug", "index", name="uq_learn_game_stops_game_index"),
        )
        op.create_index("ix_learn_game_stops_game_slug", "learn_game_stops", ["game_slug"])
    if "child_game_progress" not in have:
        op.create_table(
            "child_game_progress",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("child_id", sa.Integer(), sa.ForeignKey("children.id", ondelete="CASCADE"), nullable=False),
            sa.Column("game_slug", sa.String(80), sa.ForeignKey("learn_games.slug", ondelete="CASCADE"), nullable=False),
            sa.Column("current_stop", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("current_level", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("correct_streak", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("wrong_streak", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("completed_stops", sa.JSON(), nullable=False),
            sa.Column("last_played_at", sa.DateTime(), nullable=True),
            sa.UniqueConstraint("child_id", "game_slug", name="uq_child_game_progress_child_game"),
        )
        op.create_index("ix_child_game_progress_child_id", "child_game_progress", ["child_id"])
    if "play_sessions" not in have:
        op.create_table(
            "play_sessions",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("child_id", sa.Integer(), sa.ForeignKey("children.id", ondelete="CASCADE"), nullable=False),
            sa.Column("started_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("game_slug", sa.String(80), sa.ForeignKey("learn_games.slug", ondelete="SET NULL"), nullable=True),
            sa.Column("lesson_id", sa.Integer(), sa.ForeignKey("skills.id", ondelete="SET NULL"), nullable=True),
            sa.Column("mode", sa.String(20), nullable=False),
            sa.Column("planned_minutes", sa.Integer(), nullable=True),
            sa.Column("tz", sa.String(64), nullable=True),
            sa.Column("started_at", sa.DateTime(), nullable=False),
            sa.Column("ended_at", sa.DateTime(), nullable=True),
            sa.Column("end_reason", sa.String(20), nullable=True),
            sa.Column("stars_earned", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("answers_correct", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("answers_total", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("round_progress", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("start_stop", sa.Integer(), nullable=True),
            sa.Column("end_stop", sa.Integer(), nullable=True),
        )
        op.create_index("ix_play_sessions_child_id", "play_sessions", ["child_id"])
    if "answer_events" not in have:
        op.create_table(
            "answer_events",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("session_id", sa.String(36), sa.ForeignKey("play_sessions.id", ondelete="CASCADE"), nullable=False),
            sa.Column("child_id", sa.Integer(), sa.ForeignKey("children.id", ondelete="CASCADE"), nullable=False),
            sa.Column("client_event_id", sa.String(64), nullable=False),
            sa.Column("question_key", sa.String(120), nullable=False),
            sa.Column("stop_index", sa.Integer(), nullable=False),
            sa.Column("level", sa.Integer(), nullable=False),
            sa.Column("correct", sa.Boolean(), nullable=False),
            sa.Column("used_hint", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("answered_at", sa.DateTime(), nullable=False),
            sa.Column("stars", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("local_date", sa.Date(), nullable=False),
            sa.UniqueConstraint("client_event_id", name="uq_answer_events_client_event_id"),
        )
        op.create_index("ix_answer_events_session_id", "answer_events", ["session_id"])
        op.create_index("ix_answer_events_child_id", "answer_events", ["child_id"])
        op.create_index("ix_answer_events_local_date", "answer_events", ["local_date"])
    if "learn_settings" not in have:
        op.create_table(
            "learn_settings",
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
            sa.Column("default_play_minutes", sa.Integer(), nullable=False, server_default="15"),
            sa.Column("timezone", sa.String(64), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
        )


def downgrade() -> None:
    inspector = _inspector()
    have = set(inspector.get_table_names())
    for table in TABLES:
        if table in have:
            op.drop_table(table)
