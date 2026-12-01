"""Dictamen legal y patentes en conflicto de la fórmula (HU-10)."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("formula", sa.Column("dictamen_legal", JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("formula", "dictamen_legal")
