"""looks of registered objects, used to find items the model was not trained on

Revision ID: 0012_registered_looks
Revises: 0011_repair_substitute
Create Date: 2026-12-25 16:30:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0012_registered_looks"
down_revision: Union[str, Sequence[str], None] = "0011_repair_substitute"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("object_profiles", sa.Column("looks_json", sa.JSON(), nullable=True))
    op.add_column("inspections", sa.Column("looks_key", sa.String(length=16), nullable=False, server_default=""))


def downgrade() -> None:
    op.drop_column("inspections", "looks_key")
    op.drop_column("object_profiles", "looks_json")
