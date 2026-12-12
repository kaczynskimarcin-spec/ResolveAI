"""Create persistent tickets with database-generated IDs."""

from alembic import op
import sqlalchemy as sa

revision = "0001_create_tickets"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tickets",
        sa.Column("id", sa.Integer(), sa.Identity(always=True), nullable=False),
        sa.Column("title", sa.String(100), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("status", sa.String(20), server_default="new", nullable=False),
        sa.Column("priority", sa.String(10), server_default="medium", nullable=False),
        sa.CheckConstraint("char_length(title) > 0", name="ck_tickets_title_not_empty"),
        sa.CheckConstraint("char_length(description) > 0", name="ck_tickets_description_not_empty"),
        sa.CheckConstraint("status IN ('new', 'in_progress', 'resolved')", name="ck_tickets_status"),
        sa.CheckConstraint("priority IN ('low', 'medium', 'high')", name="ck_tickets_priority"),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    op.drop_table("tickets")
