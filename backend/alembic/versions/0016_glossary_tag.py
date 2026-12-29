"""Version glossary vectors independently of the public model name."""

import sqlalchemy as sa
from alembic import op

revision = "0016_glossary_tag"
down_revision = "0015_inspection_objects"


def upgrade() -> None:
    op.add_column("glossary_terms", sa.Column("embedding_tag", sa.String(160), nullable=True))


def downgrade() -> None:
    op.drop_column("glossary_terms", "embedding_tag")
