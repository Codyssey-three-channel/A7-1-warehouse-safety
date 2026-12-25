"""when a camera was first seen to have moved from its reference photo

Revision ID: 0013_camera_moved
Revises: 0012_registered_looks
Create Date: 2026-12-25 17:30:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0013_camera_moved"
down_revision: Union[str, Sequence[str], None] = "0012_registered_looks"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("cameras", sa.Column("moved_since", sa.DateTime(timezone=True), nullable=True))
    op.add_column("cameras", sa.Column("moved_notified_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("cameras", "moved_notified_at")
    op.drop_column("cameras", "moved_since")
