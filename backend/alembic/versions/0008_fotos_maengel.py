"""Fotos und Mängelliste

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-09
"""
from alembic import op
import sqlalchemy as sa

from app.migration_helpers import POLICIES_0008, disable_rls, enable_rls

revision = '0008'
down_revision = '0007'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'photos',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('company_id', sa.UUID(), nullable=False),
        sa.Column('distribution_id', sa.UUID(), nullable=False),
        sa.Column('circuit_id', sa.UUID(), nullable=True),
        sa.Column('stored_name', sa.String(length=100), nullable=False),
        sa.Column('caption', sa.String(length=300), nullable=False),
        sa.Column('width', sa.Integer(), nullable=False),
        sa.Column('height', sa.Integer(), nullable=False),
        sa.Column('size', sa.Integer(), nullable=False),
        sa.Column('in_report', sa.Boolean(), nullable=False),
        sa.Column('created_by_email', sa.String(length=254), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['distribution_id'], ['distributions.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['circuit_id'], ['circuits.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
    )
    for col in ('company_id', 'distribution_id', 'circuit_id', 'created_at'):
        op.create_index(op.f(f'ix_photos_{col}'), 'photos', [col])
    op.create_table(
        'defects',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('company_id', sa.UUID(), nullable=False),
        sa.Column('distribution_id', sa.UUID(), nullable=False),
        sa.Column('inspection_id', sa.UUID(), nullable=True),
        sa.Column('source_key', sa.String(length=200), nullable=False),
        sa.Column('kind', sa.String(length=20), nullable=False),
        sa.Column('location', sa.String(length=300), nullable=False),
        sa.Column('text', sa.String(length=2000), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('note', sa.String(length=1000), nullable=False),
        sa.Column('fixed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('fixed_by_email', sa.String(length=254), nullable=False),
        sa.Column('created_by_email', sa.String(length=254), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['distribution_id'], ['distributions.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['inspection_id'], ['inspections.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('distribution_id', 'source_key'),
    )
    for col in ('company_id', 'distribution_id', 'inspection_id'):
        op.create_index(op.f(f'ix_defects_{col}'), 'defects', [col])
    enable_rls(op, POLICIES_0008)


def downgrade() -> None:
    disable_rls(op, POLICIES_0008)
    op.drop_table('defects')
    op.drop_table('photos')
