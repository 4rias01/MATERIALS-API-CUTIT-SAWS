"""Ticket de evaluación de patentes para las fórmulas (HU-09)."""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(sa.schema.CreateSequence(sa.Sequence("seq_ticket_evaluacion")))
    op.add_column("formula", sa.Column("ticket_evaluacion_id", sa.String(23), nullable=True))
    op.create_unique_constraint(op.f("uq_formula_ticket_evaluacion_id"), "formula", ["ticket_evaluacion_id"])


def downgrade() -> None:
    op.drop_constraint(op.f("uq_formula_ticket_evaluacion_id"), "formula", type_="unique")
    op.drop_column("formula", "ticket_evaluacion_id")
    op.execute(sa.schema.DropSequence(sa.Sequence("seq_ticket_evaluacion")))
