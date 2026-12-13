"""Legenden-Vorlagen, Phase und Teilungseinheiten je Stromkreis, Kalender-Abo

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-13
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from app.migration_helpers import POLICIES_0009, disable_rls, enable_rls

revision = '0009'
down_revision = '0008'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('circuits', sa.Column('phase', sa.String(length=10), nullable=False, server_default=''))
    op.add_column('circuits', sa.Column('modules', sa.String(length=10), nullable=False, server_default=''))
    op.add_column('users', sa.Column('calendar_token_hash', sa.String(length=128), nullable=True))
    op.create_index(op.f('ix_users_calendar_token_hash'), 'users', ['calendar_token_hash'], unique=True)
    op.create_table(
        'legend_templates',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('company_id', sa.UUID(), nullable=False),
        sa.Column('name', sa.String(length=200), nullable=False),
        sa.Column('description', sa.String(length=1000), nullable=False),
        sa.Column('data', sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql'), nullable=False),
        sa.Column('circuit_count', sa.Integer(), nullable=False),
        sa.Column('created_by_id', sa.UUID(), nullable=True),
        sa.Column('created_by_email', sa.String(length=254), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['created_by_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_legend_templates_company_id'), 'legend_templates', ['company_id'])
    enable_rls(op, POLICIES_0009)


def downgrade() -> None:
    disable_rls(op, POLICIES_0009)
    op.drop_table('legend_templates')
    op.drop_index(op.f('ix_users_calendar_token_hash'), table_name='users')
    op.drop_column('users', 'calendar_token_hash')
    op.drop_column('circuits', 'modules')
    op.drop_column('circuits', 'phase')
