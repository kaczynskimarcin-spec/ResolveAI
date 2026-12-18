"""Add multi-category routing and durable automation jobs"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = 'a3ec707f715d'
down_revision = '12f8a65cee80'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('desk_automation_jobs',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('ticket_id', sa.Integer(), nullable=True),
    sa.Column('ticket_revision', sa.Integer(), nullable=False),
    sa.Column('analysis_id', sa.String(length=36), nullable=False),
    sa.Column('mock', sa.Boolean(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('attempts', sa.Integer(), nullable=False),
    sa.Column('lease_token', sa.String(length=36), nullable=True),
    sa.Column('lease_until', sa.DateTime(timezone=True), nullable=True),
    sa.Column('error', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['ticket_id'], ['tickets.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('analysis_id'),
    sa.UniqueConstraint('ticket_id', 'ticket_revision', name='uq_desk_automation_ticket_revision')
    )
    op.create_index(op.f('ix_desk_automation_jobs_status'), 'desk_automation_jobs', ['status'], unique=False)
    op.create_index(op.f('ix_desk_automation_jobs_ticket_id'), 'desk_automation_jobs', ['ticket_id'], unique=False)
    op.create_table('desk_submissions',
    sa.Column('key', sa.String(length=36), nullable=False),
    sa.Column('fingerprint', sa.String(length=64), nullable=False),
    sa.Column('ticket_id', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['ticket_id'], ['tickets.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('key')
    )
    op.add_column('desk_ticket_work', sa.Column('categories', postgresql.JSONB(astext_type=sa.Text()), server_default='["other"]', nullable=False))
    op.add_column('desk_ticket_work', sa.Column('supporting_team_ids', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False))
    op.execute("UPDATE desk_ticket_work SET categories = jsonb_build_array(category)")


def downgrade() -> None:
    op.drop_column('desk_ticket_work', 'supporting_team_ids')
    op.drop_column('desk_ticket_work', 'categories')
    op.drop_table('desk_submissions')
    op.drop_index(op.f('ix_desk_automation_jobs_ticket_id'), table_name='desk_automation_jobs')
    op.drop_index(op.f('ix_desk_automation_jobs_status'), table_name='desk_automation_jobs')
    op.drop_table('desk_automation_jobs')
