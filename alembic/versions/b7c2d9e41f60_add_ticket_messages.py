"""Conversation between the employee and the service desk.

Revision ID: b7c2d9e41f60
Revises: 91f4b003a201
"""
from alembic import op
import sqlalchemy as sa

revision = 'b7c2d9e41f60'
down_revision = '91f4b003a201'
branch_labels = depends_on = None


def upgrade():
    op.create_table('ticket_messages',
        sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('ticket_id', sa.Integer(), sa.ForeignKey('tickets.id', ondelete='CASCADE'), nullable=False),
        sa.Column('author', sa.String(20), nullable=False),
        sa.Column('actor', sa.String(40), nullable=False),
        sa.Column('body', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("author IN ('employee','consultant')", name='ck_message_author'))
    op.create_index('ix_ticket_messages_ticket_id', 'ticket_messages', ['ticket_id'])


def downgrade():
    op.drop_table('ticket_messages')
