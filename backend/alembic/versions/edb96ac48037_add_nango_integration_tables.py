"""add_nango_integration_tables

Revision ID: edb96ac48037
Revises: babf503bd3dc
Create Date: 2025-12-30 17:39:23.722151

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = 'edb96ac48037'
down_revision = 'babf503bd3dc'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Create nango_connections table
    op.create_table('nango_connections',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('business_profile_id', sa.UUID(), nullable=False),
        sa.Column('provider', sa.String(), nullable=False),
        sa.Column('connection_id', sa.String(), nullable=False),
        sa.Column('tenant_id', sa.String(), nullable=True),
        sa.Column('tenant_name', sa.String(), nullable=True),
        sa.Column('status', sa.String(), nullable=True),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.Column('error_code', sa.String(), nullable=True),
        sa.Column('connected_by', sa.UUID(), nullable=False),
        sa.Column('connected_at', sa.DateTime(), nullable=True),
        sa.Column('disconnected_at', sa.DateTime(), nullable=True),
        sa.Column('disconnected_by', sa.UUID(), nullable=True),
        sa.Column('last_sync_at', sa.DateTime(), nullable=True),
        sa.Column('sync_frequency', sa.String(), nullable=True),
        sa.Column('enabled_syncs', sa.JSON(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['business_profile_id'], ['business_profiles.id'], ),
        sa.ForeignKeyConstraint(['connected_by'], ['users.id'], ),
        sa.ForeignKeyConstraint(['disconnected_by'], ['users.id'], ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('connection_id')
    )
    
    # Create integration_alerts table
    op.create_table('integration_alerts',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('business_profile_id', sa.UUID(), nullable=False),
        sa.Column('connection_id', sa.UUID(), nullable=True),
        sa.Column('alert_type', sa.String(), nullable=False),
        sa.Column('severity', sa.String(), nullable=False),
        sa.Column('title', sa.String(), nullable=False),
        sa.Column('message', sa.Text(), nullable=False),
        sa.Column('status', sa.String(), nullable=True),
        sa.Column('acknowledged_by', sa.UUID(), nullable=True),
        sa.Column('acknowledged_at', sa.DateTime(), nullable=True),
        sa.Column('resolved_at', sa.DateTime(), nullable=True),
        sa.Column('resolved_by', sa.UUID(), nullable=True),
        sa.Column('resolution_note', sa.Text(), nullable=True),
        sa.Column('auto_resolve_on_success', sa.Boolean(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['acknowledged_by'], ['users.id'], ),
        sa.ForeignKeyConstraint(['business_profile_id'], ['business_profiles.id'], ),
        sa.ForeignKeyConstraint(['connection_id'], ['nango_connections.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['resolved_by'], ['users.id'], ),
        sa.PrimaryKeyConstraint('id')
    )
    
    # Create integration_audit_logs table
    op.create_table('integration_audit_logs',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('business_profile_id', sa.UUID(), nullable=False),
        sa.Column('user_id', sa.UUID(), nullable=True),
        sa.Column('is_admin_action', sa.Boolean(), nullable=True),
        sa.Column('action', sa.String(), nullable=False),
        sa.Column('provider', sa.String(), nullable=True),
        sa.Column('connection_id', sa.UUID(), nullable=True),
        sa.Column('details', sa.JSON(), nullable=True),
        sa.Column('ip_address', sa.String(), nullable=True),
        sa.Column('user_agent', sa.String(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['business_profile_id'], ['business_profiles.id'], ),
        sa.ForeignKeyConstraint(['connection_id'], ['nango_connections.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
        sa.PrimaryKeyConstraint('id')
    )
    
    # Create sync_telemetry table
    op.create_table('sync_telemetry',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('connection_id', sa.UUID(), nullable=False),
        sa.Column('sync_type', sa.String(), nullable=False),
        sa.Column('nango_sync_id', sa.String(), nullable=True),
        sa.Column('status', sa.String(), nullable=False),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.Column('error_code', sa.String(), nullable=True),
        sa.Column('started_at', sa.DateTime(), nullable=False),
        sa.Column('completed_at', sa.DateTime(), nullable=True),
        sa.Column('duration_ms', sa.Integer(), nullable=True),
        sa.Column('records_added', sa.Integer(), nullable=True),
        sa.Column('records_updated', sa.Integer(), nullable=True),
        sa.Column('records_deleted', sa.Integer(), nullable=True),
        sa.Column('triggered_by', sa.String(), nullable=False),
        sa.Column('triggered_by_user_id', sa.UUID(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['connection_id'], ['nango_connections.id'], ),
        sa.ForeignKeyConstraint(['triggered_by_user_id'], ['users.id'], ),
        sa.PrimaryKeyConstraint('id')
    )
    
    # Create indexes for better query performance
    op.create_index('ix_nango_connections_business_profile_id', 'nango_connections', ['business_profile_id'])
    op.create_index('ix_nango_connections_provider', 'nango_connections', ['provider'])
    op.create_index('ix_nango_connections_status', 'nango_connections', ['status'])
    op.create_index('ix_sync_telemetry_connection_id', 'sync_telemetry', ['connection_id'])
    op.create_index('ix_sync_telemetry_status', 'sync_telemetry', ['status'])
    op.create_index('ix_integration_alerts_business_profile_id', 'integration_alerts', ['business_profile_id'])
    op.create_index('ix_integration_alerts_status', 'integration_alerts', ['status'])
    op.create_index('ix_integration_audit_logs_business_profile_id', 'integration_audit_logs', ['business_profile_id'])
    op.create_index('ix_integration_audit_logs_action', 'integration_audit_logs', ['action'])


def downgrade() -> None:
    # Drop indexes
    op.drop_index('ix_integration_audit_logs_action', table_name='integration_audit_logs')
    op.drop_index('ix_integration_audit_logs_business_profile_id', table_name='integration_audit_logs')
    op.drop_index('ix_integration_alerts_status', table_name='integration_alerts')
    op.drop_index('ix_integration_alerts_business_profile_id', table_name='integration_alerts')
    op.drop_index('ix_sync_telemetry_status', table_name='sync_telemetry')
    op.drop_index('ix_sync_telemetry_connection_id', table_name='sync_telemetry')
    op.drop_index('ix_nango_connections_status', table_name='nango_connections')
    op.drop_index('ix_nango_connections_provider', table_name='nango_connections')
    op.drop_index('ix_nango_connections_business_profile_id', table_name='nango_connections')
    
    # Drop tables in reverse order (respect foreign key constraints)
    op.drop_table('sync_telemetry')
    op.drop_table('integration_audit_logs')
    op.drop_table('integration_alerts')
    op.drop_table('nango_connections')
