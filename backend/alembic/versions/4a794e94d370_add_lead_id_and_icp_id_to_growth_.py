"""add lead_id and icp_id to growth_artifacts

Revision ID: 4a794e94d370
Revises: e39daccc0b17
Create Date: 2026-01-20 15:56:42.684416

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = '4a794e94d370'
down_revision = 'e39daccc0b17'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Add lead_id, icp_id, and lead_context columns to growth_artifacts
    op.add_column('growth_artifacts', sa.Column('lead_id', sa.UUID(), nullable=True))
    op.add_column('growth_artifacts', sa.Column('icp_id', sa.UUID(), nullable=True))
    op.add_column('growth_artifacts', sa.Column('lead_context', postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    
    # Add foreign key constraints
    op.create_foreign_key(
        'growth_artifacts_lead_id_fkey', 
        'growth_artifacts', 
        'growth_leads', 
        ['lead_id'], 
        ['id'],
        ondelete='SET NULL'
    )
    op.create_foreign_key(
        'growth_artifacts_icp_id_fkey', 
        'growth_artifacts', 
        'growth_icps', 
        ['icp_id'], 
        ['id'],
        ondelete='SET NULL'
    )
    
    # Create indexes for the new columns
    op.create_index('ix_growth_artifacts_lead_id', 'growth_artifacts', ['lead_id'])
    op.create_index('ix_growth_artifacts_icp_id', 'growth_artifacts', ['icp_id'])


def downgrade() -> None:
    # Drop indexes
    op.drop_index('ix_growth_artifacts_icp_id', table_name='growth_artifacts')
    op.drop_index('ix_growth_artifacts_lead_id', table_name='growth_artifacts')
    
    # Drop foreign key constraints
    op.drop_constraint('growth_artifacts_icp_id_fkey', 'growth_artifacts', type_='foreignkey')
    op.drop_constraint('growth_artifacts_lead_id_fkey', 'growth_artifacts', type_='foreignkey')
    
    # Drop columns
    op.drop_column('growth_artifacts', 'lead_context')
    op.drop_column('growth_artifacts', 'icp_id')
    op.drop_column('growth_artifacts', 'lead_id')
