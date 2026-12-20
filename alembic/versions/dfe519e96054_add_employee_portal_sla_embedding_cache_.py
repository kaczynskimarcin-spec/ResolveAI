"""Add employee portal SLA embedding cache and evaluation runs"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = 'dfe519e96054'
down_revision = 'a3ec707f715d'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('evaluation_runs',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('report', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('sla_policies',
    sa.Column('priority', sa.String(length=10), nullable=False),
    sa.Column('response_minutes', sa.Integer(), nullable=False),
    sa.Column('resolution_minutes', sa.Integer(), nullable=False),
    sa.CheckConstraint('response_minutes > 0 AND resolution_minutes >= response_minutes', name='ck_sla_policy_times'),
    sa.PrimaryKeyConstraint('priority')
    )
    op.create_table('portal_cases',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('owner_hash', sa.String(length=64), nullable=False),
    sa.Column('fingerprint', sa.String(length=64), nullable=False),
    sa.Column('ticket_id', sa.Integer(), nullable=True),
    sa.Column('analysis_id', sa.String(length=36), nullable=False),
    sa.Column('state', sa.String(length=20), nullable=False),
    sa.Column('mock', sa.Boolean(), nullable=False),
    sa.Column('consultant_involved', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('confirmed_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['ticket_id'], ['tickets.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('analysis_id'),
    sa.UniqueConstraint('ticket_id')
    )
    op.create_index(op.f('ix_portal_cases_owner_hash'), 'portal_cases', ['owner_hash'], unique=False)
    op.create_table('sla_clocks',
    sa.Column('ticket_id', sa.Integer(), nullable=False),
    sa.Column('policy_snapshot', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('response_due', sa.DateTime(timezone=True), nullable=False),
    sa.Column('resolution_due', sa.DateTime(timezone=True), nullable=False),
    sa.Column('first_response_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('response_breached_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('resolution_breached_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['ticket_id'], ['tickets.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('ticket_id')
    )
    op.create_index(op.f('ix_sla_clocks_resolution_due'), 'sla_clocks', ['resolution_due'], unique=False)
    op.create_index(op.f('ix_sla_clocks_response_due'), 'sla_clocks', ['response_due'], unique=False)
    op.create_table('knowledge_embeddings',
    sa.Column('chunk_id', sa.Integer(), nullable=False),
    sa.Column('model', sa.String(length=100), nullable=False),
    sa.Column('dimensions', sa.Integer(), nullable=False),
    sa.Column('content_hash', sa.String(length=64), nullable=False),
    sa.Column('vector', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.ForeignKeyConstraint(['chunk_id'], ['desk_knowledge_chunks.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('chunk_id')
    )
    op.add_column('desk_knowledge', sa.Column('employee_visible', sa.Boolean(), server_default='false', nullable=False))


def downgrade() -> None:
    op.drop_column('desk_knowledge', 'employee_visible')
    op.drop_table('knowledge_embeddings')
    op.drop_index(op.f('ix_sla_clocks_response_due'), table_name='sla_clocks')
    op.drop_index(op.f('ix_sla_clocks_resolution_due'), table_name='sla_clocks')
    op.drop_table('sla_clocks')
    op.drop_index(op.f('ix_portal_cases_owner_hash'), table_name='portal_cases')
    op.drop_table('portal_cases')
    op.drop_table('sla_policies')
    op.drop_table('evaluation_runs')
