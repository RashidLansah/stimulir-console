"""add skill_executions table

Revision ID: ed3507617d2a
Revises: plaid001
Create Date: 2026-03-30 23:48:33.022044

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = 'ed3507617d2a'
down_revision = 'plaid001'
branch_labels = None
depends_on = None


def _create_policy_if_missing(table_name: str, policy_name: str, role_name: str) -> None:
    op.execute(
        f"""
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1
                FROM pg_policies
                WHERE schemaname = 'public'
                  AND tablename = '{table_name}'
                  AND policyname = '{policy_name}'
            ) THEN
                EXECUTE 'CREATE POLICY {policy_name} ON {table_name} FOR ALL TO {role_name} USING (true) WITH CHECK (true)';
            END IF;
        END
        $$;
        """
    )


def _enable_rls(table_name: str) -> None:
    op.execute(f"ALTER TABLE {table_name} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table_name} FORCE ROW LEVEL SECURITY")
    _create_policy_if_missing(table_name, "service_role_bypass", "service_role")
    _create_policy_if_missing(table_name, "postgres_bypass", "postgres")


def _disable_rls(table_name: str) -> None:
    op.execute(f"DROP POLICY IF EXISTS service_role_bypass ON {table_name}")
    op.execute(f"DROP POLICY IF EXISTS postgres_bypass ON {table_name}")
    op.execute(f"ALTER TABLE {table_name} NO FORCE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table_name} DISABLE ROW LEVEL SECURITY")


def upgrade() -> None:
    op.create_table('skill_executions',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('business_profile_id', sa.UUID(), nullable=False),
    sa.Column('skill_id', sa.String(), nullable=False),
    sa.Column('skill_version', sa.String(), nullable=True),
    sa.Column('match_tier', sa.String(), nullable=True),
    sa.Column('match_score', sa.Float(), nullable=True),
    sa.Column('user_message', sa.Text(), nullable=True),
    sa.Column('ops_domain', sa.String(), nullable=True),
    sa.Column('capability_keys', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('invocation_id', sa.UUID(), nullable=True),
    sa.Column('chat_session_id', sa.String(), nullable=True),
    sa.Column('outcome', sa.String(), nullable=False),
    sa.Column('user_corrected', sa.Boolean(), nullable=False),
    sa.Column('correction_diff', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('execution_time_ms', sa.Integer(), nullable=True),
    sa.Column('reflection_status', sa.String(), nullable=False),
    sa.Column('reflection_result', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('reflected_at', sa.DateTime(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['business_profile_id'], ['business_profiles.id'], ),
    sa.ForeignKeyConstraint(['invocation_id'], ['capability_invocations.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_skill_executions_business_profile_id'), 'skill_executions', ['business_profile_id'], unique=False)
    op.create_index(op.f('ix_skill_executions_invocation_id'), 'skill_executions', ['invocation_id'], unique=False)
    op.create_index(op.f('ix_skill_executions_skill_id'), 'skill_executions', ['skill_id'], unique=False)

    # Enable Row Level Security for Supabase
    _enable_rls("skill_executions")


def downgrade() -> None:
    # Disable RLS and drop policies before dropping the table
    _disable_rls("skill_executions")

    op.drop_index(op.f('ix_skill_executions_skill_id'), table_name='skill_executions')
    op.drop_index(op.f('ix_skill_executions_invocation_id'), table_name='skill_executions')
    op.drop_index(op.f('ix_skill_executions_business_profile_id'), table_name='skill_executions')
    op.drop_table('skill_executions')
