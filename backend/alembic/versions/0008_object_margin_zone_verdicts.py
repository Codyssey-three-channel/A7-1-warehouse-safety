"""per-object safety margin and per-zone verdicts

Revision ID: 0008_object_margin
Revises: 0007_reminders_planned_use
Create Date: 2026-12-22 20:00:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0008_object_margin"
down_revision: Union[str, Sequence[str], None] = "0007_reminders_planned_use"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("object_profiles", sa.Column("safety_margin_cm", sa.Float(), nullable=True))
    op.add_column("inspections", sa.Column("zone_verdicts_json", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("inspections", "zone_verdicts_json")
    op.drop_column("object_profiles", "safety_margin_cm")
