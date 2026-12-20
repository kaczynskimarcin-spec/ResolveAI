"""Add content-addressed semantic vectors and isolated evaluation experiments.

Revision ID: 72cf1a8b0031
Revises: dfe519e96054
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "72cf1a8b0031"
down_revision = "dfe519e96054"
branch_labels = depends_on = None


def upgrade():
    op.create_table("semantic_vectors", sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("model", sa.String(100), nullable=False), sa.Column("dimensions", sa.Integer, nullable=False),
        sa.Column("vector", postgresql.JSONB, nullable=False))
    op.create_table("evaluation_experiments", sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("fingerprint", sa.String(64), nullable=False), sa.Column("status", sa.String(20), nullable=False),
        sa.Column("step", sa.Integer, nullable=False), sa.Column("budget_usd", sa.Float, nullable=False),
        sa.Column("charged_usd", sa.Float, nullable=False), sa.Column("reserved_usd", sa.Float, nullable=False),
        sa.Column("snapshot", postgresql.JSONB, nullable=False), sa.Column("report", postgresql.JSONB, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False))


def downgrade():
    op.drop_table("evaluation_experiments")
    op.drop_table("semantic_vectors")
