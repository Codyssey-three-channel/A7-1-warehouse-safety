"""add v_llm_ro views (F-12a read-only least-privilege views)

Revision ID: 0003_llm_views
Revises: 0002_report_pdf
Create Date: 2026-12-20 03:35:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0003_llm_views"
down_revision: Union[str, Sequence[str], None] = "0002_report_pdf"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    for name in ("v_llm_events", "v_llm_zones", "v_llm_inspections"):
        op.execute(f"DROP VIEW IF EXISTS {name}")

    op.execute(
        """
        CREATE VIEW v_llm_events AS
        SELECT id, site_id, zone_id, alert_level, action_status, human_reason,
               inspection_verdict, absence_subtype, title, occurrence_count,
               opened_at, acknowledged_at, resolved_at
        FROM events
        """
    )
    op.execute(
        """
        CREATE VIEW v_llm_zones AS
        SELECT id, site_id, line_id, camera_id, name, is_priority_safety, is_active, version
        FROM zones
        """
    )
    op.execute(
        """
        CREATE VIEW v_llm_inspections AS
        SELECT id, site_id, camera_id, zone_id, captured_at, observation_status,
               inspection_verdict, is_available, error_code, calibration_missing,
               model_id, model_version
        FROM inspections
        """
    )


def downgrade() -> None:
    for name in ("v_llm_events", "v_llm_zones", "v_llm_inspections"):
        op.execute(f"DROP VIEW IF EXISTS {name}")
