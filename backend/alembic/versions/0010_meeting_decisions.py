"""under-repair state and object names on events

Revision ID: 0010_meeting_decisions
Revises: 0009_glossary
Create Date: 2026-12-23 18:00:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0010_meeting_decisions"
down_revision: Union[str, Sequence[str], None] = "0009_glossary"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_COLUMNS = (
    "id, site_id, zone_id, alert_level, action_status, human_reason, inspection_verdict, absence_subtype, "
    "title, occurrence_count, opened_at, acknowledged_at, resolved_at"
)


def _event_view(columns: str) -> None:
    # 권한은 배포할 때 이어서 도는 post_migrate_hardening.sql이 다시 준다 (0003과 같다)
    op.execute("DROP VIEW IF EXISTS v_llm_events")
    op.execute(f"CREATE VIEW v_llm_events AS SELECT {columns} FROM events")


def upgrade() -> None:
    op.add_column("planned_uses", sa.Column("kind", sa.String(length=16), nullable=False, server_default="IN_USE"))
    op.add_column("events", sa.Column("object_classes", sa.String(length=200), nullable=False, server_default=""))
    op.execute(
        "UPDATE events SET object_classes = (SELECT ',' || LOWER(p.model_class_name) || ',' FROM object_profiles p WHERE p.id = events.object_profile_id) "
        "WHERE object_profile_id IN (SELECT id FROM object_profiles)"
    )
    _event_view(f"{_COLUMNS}, object_classes")


def downgrade() -> None:
    _event_view(_COLUMNS)
    op.drop_column("events", "object_classes")
    op.drop_column("planned_uses", "kind")
