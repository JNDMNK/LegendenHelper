"""kunden

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-09
"""
from alembic import op
import sqlalchemy as sa

from app.migration_helpers import POLICIES_0006, disable_rls, enable_rls

revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'customers',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('company_id', sa.UUID(), nullable=False),
        sa.Column('name', sa.String(length=200), nullable=False),
        sa.Column('customer_number', sa.String(length=50), nullable=False),
        sa.Column('street', sa.String(length=200), nullable=False),
        sa.Column('zip_code', sa.String(length=20), nullable=False),
        sa.Column('city', sa.String(length=100), nullable=False),
        sa.Column('contact', sa.String(length=200), nullable=False),
        sa.Column('phone', sa.String(length=50), nullable=False),
        sa.Column('email', sa.String(length=254), nullable=False),
        sa.Column('note', sa.String(length=1000), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_customers_company_id'), 'customers', ['company_id'])
    op.add_column('projects', sa.Column('customer_id', sa.UUID(), nullable=True))
    op.add_column('projects', sa.Column('customer_number', sa.String(length=50), server_default='', nullable=False))
    op.create_index(op.f('ix_projects_customer_id'), 'projects', ['customer_id'])
    op.create_foreign_key('fk_projects_customer_id', 'projects', 'customers', ['customer_id'], ['id'],
                          ondelete='SET NULL')
    enable_rls(op, POLICIES_0006)


def downgrade() -> None:
    disable_rls(op, POLICIES_0006)
    op.drop_constraint('fk_projects_customer_id', 'projects', type_='foreignkey')
    op.drop_index(op.f('ix_projects_customer_id'), 'projects')
    op.drop_column('projects', 'customer_number')
    op.drop_column('projects', 'customer_id')
    op.drop_table('customers')
