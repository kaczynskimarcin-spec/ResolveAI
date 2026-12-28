"""User identities, revocable sessions and persistent sign-in throttles.

Revision ID: 91f4b003a201
Revises: 72cf1a8b0031
"""
from alembic import op
import sqlalchemy as sa

revision = '91f4b003a201'
down_revision = '72cf1a8b0031'
branch_labels = depends_on = None


def upgrade():
    op.create_table('auth_users',
        sa.Column('id',sa.String(36),primary_key=True),
        sa.Column('login',sa.String(254),nullable=False,unique=True),
        sa.Column('name',sa.String(150),nullable=False),sa.Column('role',sa.String(20),nullable=False),
        sa.Column('active',sa.Boolean(),nullable=False),sa.Column('password_hash',sa.Text()),
        sa.Column('must_change_password',sa.Boolean(),nullable=False),
        sa.Column('oidc_issuer',sa.String(500)),sa.Column('oidc_subject',sa.String(255)),
        sa.Column('revision',sa.Integer(),nullable=False),
        sa.Column('created_at',sa.DateTime(timezone=True),server_default=sa.func.now(),nullable=False),
        sa.CheckConstraint("role IN ('employee','consultant','admin')",name='ck_auth_role'),
        sa.UniqueConstraint('oidc_issuer','oidc_subject',name='uq_auth_oidc_subject'))
    op.create_table('auth_sessions',sa.Column('token_hash',sa.String(64),primary_key=True),
        sa.Column('user_id',sa.String(36),sa.ForeignKey('auth_users.id',ondelete='CASCADE'),nullable=False),
        sa.Column('user_revision',sa.Integer(),nullable=False),sa.Column('csrf',sa.String(64),nullable=False),
        sa.Column('expires_at',sa.DateTime(timezone=True),nullable=False),
        sa.Column('last_seen_at',sa.DateTime(timezone=True),nullable=False))
    op.create_index('ix_auth_sessions_user_id','auth_sessions',['user_id'])
    op.create_index('ix_auth_sessions_expires_at','auth_sessions',['expires_at'])
    op.create_table('auth_throttles',sa.Column('key',sa.String(64),primary_key=True),
        sa.Column('failures',sa.Integer(),nullable=False),sa.Column('window_start',sa.DateTime(timezone=True),nullable=False))


def downgrade():
    op.drop_table('auth_throttles')
    op.drop_table('auth_sessions')
    op.drop_table('auth_users')
