"""messprotokoll

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-08
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from app.migration_helpers import POLICIES_0004, disable_rls, enable_rls

revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None

_JSON = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql')


def upgrade() -> None:
    op.create_table(
        'inspections',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('company_id', sa.UUID(), nullable=False),
        sa.Column('distribution_id', sa.UUID(), nullable=False),
        sa.Column('number', sa.String(length=50), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('header', _JSON, nullable=False),
        sa.Column('signatures', _JSON, nullable=False),
        sa.Column('snapshot', _JSON, nullable=False),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('created_by_id', sa.UUID(), nullable=True),
        sa.Column('closed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('closed_by_email', sa.String(length=254), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['distribution_id'], ['distributions.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['created_by_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_inspections_company_id'), 'inspections', ['company_id'])
    op.create_index(op.f('ix_inspections_distribution_id'), 'inspections', ['distribution_id'])
    op.create_table(
        'measurements',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('company_id', sa.UUID(), nullable=False),
        sa.Column('inspection_id', sa.UUID(), nullable=False),
        sa.Column('circuit_id', sa.UUID(), nullable=True),
        sa.Column('label', sa.String(length=300), nullable=False),
        sa.Column('values', _JSON, nullable=False),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('updated_by_email', sa.String(length=254), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['inspection_id'], ['inspections.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['circuit_id'], ['circuits.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('inspection_id', 'circuit_id'),
    )
    op.create_index(op.f('ix_measurements_company_id'), 'measurements', ['company_id'])
    op.create_index(op.f('ix_measurements_inspection_id'), 'measurements', ['inspection_id'])
    op.create_index(op.f('ix_measurements_circuit_id'), 'measurements', ['circuit_id'])
    enable_rls(op, POLICIES_0004)


def downgrade() -> None:
    disable_rls(op, POLICIES_0004)
    op.drop_table('measurements')
    op.drop_table('inspections')
