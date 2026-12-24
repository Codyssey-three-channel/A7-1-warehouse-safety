"""add_reports_pdf_asset_id

Revision ID: 0002_report_pdf
Revises: 0001_initial
Create Date: 2026-12-20 03:18:15.743429
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = '0002_report_pdf'
down_revision: str | None = '0001_initial'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table('reports', schema=None) as batch_op:
        batch_op.add_column(sa.Column('pdf_asset_id', sa.String(length=36), nullable=True))
        batch_op.create_foreign_key('fk_reports_pdf_asset_id', 'evidence_assets', ['pdf_asset_id'], ['id'])


def downgrade() -> None:
    with op.batch_alter_table('reports', schema=None) as batch_op:
        batch_op.drop_constraint('fk_reports_pdf_asset_id', type_='foreignkey')
        batch_op.drop_column('pdf_asset_id')
