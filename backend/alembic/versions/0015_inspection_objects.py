"""which objects an inspection was about, so records can be found by object name

Revision ID: 0015_inspection_objects
Revises: 0014_reference_by_light
Create Date: 2026-12-25 21:00:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0015_inspection_objects"
down_revision: Union[str, Sequence[str], None] = "0014_reference_by_light"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_COLUMNS = (
    "id, site_id, camera_id, zone_id, captured_at, observation_status, inspection_verdict, is_available, "
    "error_code, calibration_missing, model_id, model_version"
)


def _inspection_view(columns: str) -> None:
    # 권한은 배포할 때 이어서 도는 post_migrate_hardening.sql이 다시 준다 (0003과 같다)
    op.execute("DROP VIEW IF EXISTS v_llm_inspections")
    op.execute(f"CREATE VIEW v_llm_inspections AS SELECT {columns} FROM inspections")


def upgrade() -> None:
    # 이미 있는 기록은 비워 둔다. 그때 어떤 물건을 보던 규칙이었는지 남아 있지 않아 지금 규칙으로 채우면 틀릴 수 있다
    op.add_column("inspections", sa.Column("object_verdicts", sa.Text(), nullable=True))
    _inspection_view(f"{_COLUMNS}, object_verdicts")


def downgrade() -> None:
    _inspection_view(_COLUMNS)
    op.drop_column("inspections", "object_verdicts")
