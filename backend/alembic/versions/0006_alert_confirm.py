"""add consecutive-observation tracking for alerts

Revision ID: 0006_alert_confirm
Revises: 0005_change_gate
Create Date: 2026-12-22 12:00:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0006_alert_confirm"
down_revision: Union[str, Sequence[str], None] = "0005_change_gate"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("zone_rules", sa.Column("violation_alert_sec", sa.Integer(), nullable=False, server_default="60"))
    op.create_table(
        "rule_alert_streaks",
        sa.Column("rule_id", sa.String(length=36), sa.ForeignKey("zone_rules.id"), primary_key=True),
        sa.Column("site_id", sa.String(length=36), sa.ForeignKey("sites.id"), nullable=False),
        sa.Column("counts_json", sa.JSON(), nullable=False),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("first_inspection_id", sa.String(length=36), nullable=True),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_rule_alert_streaks_site_id", "rule_alert_streaks", ["site_id"])


def downgrade() -> None:
    op.drop_index("ix_rule_alert_streaks_site_id", table_name="rule_alert_streaks")
    op.drop_table("rule_alert_streaks")
    op.drop_column("zone_rules", "violation_alert_sec")
