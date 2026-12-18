"""Add service desk workflows knowledge and audit"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '12f8a65cee80'
down_revision = '0001_create_tickets'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('desk_knowledge',
    sa.Column('id', sa.Integer(), sa.Identity(always=True), nullable=False),
    sa.Column('title', sa.String(length=200), nullable=False),
    sa.Column('content', sa.Text(), nullable=False),
    sa.Column('active', sa.Boolean(), nullable=False),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('desk_settings',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('revision', sa.Integer(), nullable=False),
    sa.Column('values', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.CheckConstraint('id = 1', name='ck_desk_settings_singleton'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('desk_teams',
    sa.Column('id', sa.Integer(), sa.Identity(always=True), nullable=False),
    sa.Column('name', sa.String(length=100), nullable=False),
    sa.Column('description', sa.Text(), nullable=False),
    sa.Column('active', sa.Boolean(), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('name')
    )
    op.create_table('desk_analyses',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('ticket_id', sa.Integer(), nullable=True),
    sa.Column('ticket_revision', sa.Integer(), nullable=False),
    sa.Column('ticket_hash', sa.String(length=64), nullable=False),
    sa.Column('mock', sa.Boolean(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('review', sa.String(length=20), nullable=False),
    sa.Column('config_revision', sa.Integer(), nullable=False),
    sa.Column('prompt_snapshot', sa.Text(), nullable=False),
    sa.Column('sources', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('result', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('metrics', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('reserved_usd', sa.Float(), nullable=False),
    sa.Column('cost_usd', sa.Float(), nullable=True),
    sa.Column('error', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['ticket_id'], ['tickets.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_desk_analyses_created_at'), 'desk_analyses', ['created_at'], unique=False)
    op.create_index(op.f('ix_desk_analyses_ticket_id'), 'desk_analyses', ['ticket_id'], unique=False)
    op.create_table('desk_audit',
    sa.Column('id', sa.Integer(), sa.Identity(always=True), nullable=False),
    sa.Column('ticket_id', sa.Integer(), nullable=True),
    sa.Column('action', sa.String(length=60), nullable=False),
    sa.Column('actor', sa.String(length=40), nullable=False),
    sa.Column('details', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['ticket_id'], ['tickets.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_desk_audit_ticket_id'), 'desk_audit', ['ticket_id'], unique=False)
    op.create_table('desk_knowledge_chunks',
    sa.Column('id', sa.Integer(), sa.Identity(always=True), nullable=False),
    sa.Column('document_id', sa.Integer(), nullable=False),
    sa.Column('title', sa.String(length=200), nullable=False),
    sa.Column('content', sa.Text(), nullable=False),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.Column('search_vector', postgresql.TSVECTOR(), sa.Computed("to_tsvector('simple'::regconfig, title || ' ' || content)", persisted=True), nullable=False),
    sa.ForeignKeyConstraint(['document_id'], ['desk_knowledge.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_desk_knowledge_chunks_document_id'), 'desk_knowledge_chunks', ['document_id'], unique=False)
    op.create_index('ix_desk_knowledge_search', 'desk_knowledge_chunks', ['search_vector'], unique=False, postgresql_using='gin')
    op.create_table('desk_ticket_work',
    sa.Column('ticket_id', sa.Integer(), nullable=False),
    sa.Column('team_id', sa.Integer(), nullable=True),
    sa.Column('category', sa.String(length=30), nullable=False),
    sa.Column('escalated', sa.Boolean(), nullable=False),
    sa.Column('escalation_reason', sa.Text(), nullable=False),
    sa.Column('handling_minutes', sa.Float(), nullable=False),
    sa.CheckConstraint('handling_minutes >= 0', name='ck_desk_handling_nonnegative'),
    sa.ForeignKeyConstraint(['team_id'], ['desk_teams.id'], ),
    sa.ForeignKeyConstraint(['ticket_id'], ['tickets.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('ticket_id')
    )
    # Preserve unknown dates on historical tickets; defaults apply only to new rows.
    op.add_column('tickets', sa.Column('created_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('tickets', sa.Column('updated_at', sa.DateTime(timezone=True), nullable=True))
    op.alter_column('tickets', 'created_at', server_default=sa.text('now()'))
    op.alter_column('tickets', 'updated_at', server_default=sa.text('now()'))
    op.add_column('tickets', sa.Column('resolved_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('tickets', sa.Column('revision', sa.Integer(), server_default='1', nullable=False))


def downgrade() -> None:
    op.drop_column('tickets', 'revision')
    op.drop_column('tickets', 'resolved_at')
    op.drop_column('tickets', 'updated_at')
    op.drop_column('tickets', 'created_at')
    op.drop_table('desk_ticket_work')
    op.drop_index('ix_desk_knowledge_search', table_name='desk_knowledge_chunks', postgresql_using='gin')
    op.drop_index(op.f('ix_desk_knowledge_chunks_document_id'), table_name='desk_knowledge_chunks')
    op.drop_table('desk_knowledge_chunks')
    op.drop_index(op.f('ix_desk_audit_ticket_id'), table_name='desk_audit')
    op.drop_table('desk_audit')
    op.drop_index(op.f('ix_desk_analyses_ticket_id'), table_name='desk_analyses')
    op.drop_index(op.f('ix_desk_analyses_created_at'), table_name='desk_analyses')
    op.drop_table('desk_analyses')
    op.drop_table('desk_teams')
    op.drop_table('desk_settings')
    op.drop_table('desk_knowledge')
