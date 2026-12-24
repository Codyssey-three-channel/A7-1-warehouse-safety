"""add detection reuse (change gate) columns to inspections

Revision ID: 0005_change_gate
Revises: 0004_revoked_tokens
Create Date: 2026-12-22 08:00:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0005_change_gate"
down_revision: Union[str, Sequence[str], None] = "0004_revoked_tokens"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_COLUMNS = (
    ("detection_source", sa.String(length=20)),
    ("detection_ref_inspection_id", sa.String(length=36)),
    ("change_score", sa.Float()),
    ("raw_detections_json", sa.JSON()),
)


# batch_alter_table은 SQLite에서 테이블을 다시 만들어 v_llm_inspections 뷰(0003)와 충돌한다.
# 외래 키 없이 열만 더하면 기존 행과 뷰를 건드리지 않는다.
def upgrade() -> None:
    for name, type_ in _COLUMNS:
        op.add_column("inspections", sa.Column(name, type_, nullable=True))


def downgrade() -> None:
    for name, _ in reversed(_COLUMNS):
        op.drop_column("inspections", name)
