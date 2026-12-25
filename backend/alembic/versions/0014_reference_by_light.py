"""more reference photos per camera, one for each kind of light

Revision ID: 0014_reference_by_light
Revises: 0013_camera_moved
Create Date: 2026-12-25 20:30:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0014_reference_by_light"
down_revision: Union[str, Sequence[str], None] = "0013_camera_moved"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("cameras", sa.Column("ref_extra_ids_json", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("cameras", "ref_extra_ids_json")
