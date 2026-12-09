"""messgeraete

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-09
"""
from alembic import op
import sqlalchemy as sa

from app.migration_helpers import POLICIES_0005, disable_rls, enable_rls

revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'measuring_devices',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('company_id', sa.UUID(), nullable=False),
        sa.Column('manufacturer', sa.String(length=100), nullable=False),
        sa.Column('model', sa.String(length=100), nullable=False),
        sa.Column('serial_number', sa.String(length=100), nullable=False),
        sa.Column('calibrated_until', sa.Date(), nullable=True),
        sa.Column('note', sa.String(length=500), nullable=False),
        sa.Column('active', sa.Boolean(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_measuring_devices_company_id'), 'measuring_devices', ['company_id'])
    enable_rls(op, POLICIES_0005)


def downgrade() -> None:
    disable_rls(op, POLICIES_0005)
    op.drop_table('measuring_devices')
