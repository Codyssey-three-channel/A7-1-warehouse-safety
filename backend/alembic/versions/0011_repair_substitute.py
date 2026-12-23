"""substitute item for an approved repair in an important zone

Revision ID: 0011_repair_substitute
Revises: 0010_meeting_decisions
Create Date: 2026-12-23 18:30:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0011_repair_substitute"
down_revision: Union[str, Sequence[str], None] = "0010_meeting_decisions"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("planned_uses", sa.Column("substitute", sa.String(length=120), nullable=False, server_default=""))


def downgrade() -> None:
    op.drop_column("planned_uses", "substitute")
