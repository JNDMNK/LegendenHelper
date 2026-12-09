"""abweichende Absicherung fuers Messprotokoll

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-09
"""
from alembic import op
import sqlalchemy as sa

revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('circuits', sa.Column('protocol_rated_current', sa.String(length=20), server_default='',
                                        nullable=False))
    op.add_column('circuits', sa.Column('protocol_characteristic', sa.String(length=20), server_default='',
                                        nullable=False))


def downgrade() -> None:
    op.drop_column('circuits', 'protocol_characteristic')
    op.drop_column('circuits', 'protocol_rated_current')
