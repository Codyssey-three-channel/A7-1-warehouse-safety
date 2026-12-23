"""reminders, quantity range, other-item check and planned use

Revision ID: 0007_reminders_planned_use
Revises: 0006_alert_confirm
Create Date: 2026-12-22 15:00:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0007_reminders_planned_use"
down_revision: Union[str, Sequence[str], None] = "0006_alert_confirm"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# 외래 키 없이 열만 더한다. 이유는 0005 참고(SQLite 뷰 충돌)
_COLUMNS = (
    ("events", sa.Column("remind_count", sa.Integer(), nullable=False, server_default="0")),
    ("events", sa.Column("last_notified_at", sa.DateTime(timezone=True), nullable=True)),
    ("events", sa.Column("escalated_at", sa.DateTime(timezone=True), nullable=True)),
    ("object_profiles", sa.Column("max_qty", sa.Integer(), nullable=True)),
    ("object_profiles", sa.Column("is_hazardous", sa.Boolean(), nullable=False, server_default=sa.false())),
    ("zone_rules", sa.Column("check_other_items", sa.Boolean(), nullable=False, server_default=sa.false())),
)


def _report_granularity(values: str) -> None:
    with op.batch_alter_table("reports") as batch:
        batch.drop_constraint("chk_report_granularity", type_="check")
        batch.create_check_constraint("chk_report_granularity", f"granularity IN ({values})")


def upgrade() -> None:
    _report_granularity("'DAILY','WEEKLY','MONTHLY','YEARLY'")
    for table, column in _COLUMNS:
        op.add_column(table, column)
    op.create_table(
        "planned_uses",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("site_id", sa.String(length=36), sa.ForeignKey("sites.id"), nullable=False),
        sa.Column("zone_id", sa.String(length=36), sa.ForeignKey("zones.id"), nullable=False),
        sa.Column("target", sa.String(length=120), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(length=36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_planned_uses_site_id", "planned_uses", ["site_id"])
    op.create_index("ix_planned_uses_zone_id", "planned_uses", ["zone_id"])


def downgrade() -> None:
    # 일간 보고서가 남아 있으면 제약 조건 때문에 실패한다. 지울지는 사람이 정한다
    _report_granularity("'WEEKLY','MONTHLY','YEARLY'")
    op.drop_index("ix_planned_uses_zone_id", table_name="planned_uses")
    op.drop_index("ix_planned_uses_site_id", table_name="planned_uses")
    op.drop_table("planned_uses")
    for table, column in reversed(_COLUMNS):
        op.drop_column(table, column.name)
