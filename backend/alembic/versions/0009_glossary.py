"""site glossary for natural-language queries

Revision ID: 0009_glossary
Revises: 0008_object_margin
Create Date: 2026-12-23 16:00:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0009_glossary"
down_revision: Union[str, Sequence[str], None] = "0008_object_margin"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "glossary_terms",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("site_id", sa.String(length=36), sa.ForeignKey("sites.id"), nullable=False),
        sa.Column("term", sa.String(length=60), nullable=False),
        sa.Column("term_key", sa.String(length=60), nullable=False),
        sa.Column("meaning", sa.String(length=300), nullable=False),
        sa.Column("embedding_json", sa.JSON(), nullable=False),
        sa.Column("embedding_model", sa.String(length=120), nullable=False),
        sa.Column("created_by", sa.String(length=36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("site_id", "term_key", name="uq_glossary_term"),
    )
    op.create_index("ix_glossary_terms_site_id", "glossary_terms", ["site_id"])
    op.create_table(
        "glossary_gaps",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("site_id", sa.String(length=36), sa.ForeignKey("sites.id"), nullable=False),
        sa.Column("term", sa.String(length=60), nullable=False),
        sa.Column("term_key", sa.String(length=60), nullable=False),
        sa.Column("question", sa.String(length=500), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("asked_count", sa.Integer(), nullable=False),
        sa.Column("last_asked_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("site_id", "term_key", name="uq_glossary_gap"),
        sa.CheckConstraint("status IN ('OPEN','ADDED','DISMISSED')", name="chk_glossary_gap_status"),
    )
    op.create_index("ix_glossary_gaps_site_id", "glossary_gaps", ["site_id"])


def downgrade() -> None:
    op.drop_table("glossary_gaps")
    op.drop_table("glossary_terms")
