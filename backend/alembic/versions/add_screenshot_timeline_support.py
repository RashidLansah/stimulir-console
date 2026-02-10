"""
Alembic migration: Add screenshot and timeline support for lightpanda executor

Revision ID: add_screenshot_timeline_support
Revises: previous_revision
Create Date: 2026-02-08
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from datetime import datetime


# revision identifiers, used by Alembic.
revision = 'add_screenshot_timeline_support'
down_revision = None  # Set this to your latest migration
branch_labels = None
depends_on = None


def upgrade():
    # Add screenshot_urls column to tasks table
    op.add_column(
        'tasks',
        sa.Column(
            'screenshot_urls',
            postgresql.JSONB(astext_type=sa.Text()),
            server_default='[]',
            nullable=True,
            comment='Array of screenshot URLs from step execution (lightpanda/chrome)'
        )
    )
    
    # Add execution_timeline column for detailed step traces
    op.add_column(
        'tasks',
        sa.Column(
            'execution_timeline',
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
            comment='JSON timeline of execution steps with actions, timestamps, and results'
        )
    )
    
    # Add executor_type to track which browser was used
    op.add_column(
        'tasks',
        sa.Column(
            'executor_type',
            sa.String(),
            server_default='browser_use',
            nullable=True,
            comment='Browser executor used: browser_use, lightpanda, or chrome_headless'
        )
    )
    
    # Create index on executor_type for filtering
    op.create_index(
        'ix_tasks_executor_type',
        'tasks',
        ['executor_type'],
        unique=False
    )
    
    # Create step_definitions table for database-driven steps
    op.create_table(
        'step_definitions',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column(
            'flow_name',
            sa.String(),
            nullable=False,
            comment='Name of the flow (e.g., xero_login, bank_reconciliation)'
        ),
        sa.Column(
            'step_number',
            sa.Integer(),
            nullable=False,
            comment='Step order within the flow'
        ),
        sa.Column(
            'action',
            sa.String(),
            nullable=False,
            comment='Action type: navigate, click, fill, wait_for_selector, etc.'
        ),
        sa.Column(
            'selector',
            sa.Text(),
            nullable=True,
            comment='CSS selector for target element'
        ),
        sa.Column(
            'value',
            sa.Text(),
            nullable=True,
            comment='Value to fill or URL to navigate. Supports {{variable}} substitution.'
        ),
        sa.Column(
            'milestone',
            sa.Boolean(),
            nullable=False,
            default=False,
            comment='Capture screenshot after this step for verification'
        ),
        sa.Column(
            'timeout',
            sa.Integer(),
            nullable=False,
            default=10000,
            comment='Timeout in milliseconds for this step'
        ),
        sa.Column(
            'retry_count',
            sa.Integer(),
            nullable=False,
            default=0,
            comment='Number of retries on failure before marking step as failed'
        ),
        sa.Column(
            'condition',
            sa.Text(),
            nullable=True,
            comment='Conditional logic for step execution (e.g., "skip if already logged in")'
        ),
        sa.Column(
            'created_at',
            sa.DateTime(),
            nullable=False,
            default=datetime.utcnow
        ),
        sa.Column(
            'updated_at',
            sa.DateTime(),
            nullable=False,
            default=datetime.utcnow,
            onupdate=datetime.utcnow
        ),
    )
    
    # Create index for flow lookups
    op.create_index(
        'ix_step_definitions_flow',
        'step_definitions',
        ['flow_name', 'step_number']
    )
    
    # Insert step definitions using raw SQL
    now = datetime.utcnow()
    
    # xero_login steps (7 steps)
    xero_login_steps = [
        ('xero_login', 1, 'navigate', None, 'https://login.xero.com/', True, 15000, 0, None),
        ('xero_login', 2, 'wait_for_selector', '[data-testid="xero-dashboard"], input[type="email"]', None, False, 10000, 0, None),
        ('xero_login', 3, 'check_login_state', None, None, True, 5000, 0, 'if dashboard visible, skip to end'),
        ('xero_login', 4, 'fill', 'input[type="email"]', '{{xero_email}}', False, 5000, 0, None),
        ('xero_login', 5, 'fill', 'input[type="password"]', '{{xero_password}}', False, 5000, 0, None),
        ('xero_login', 6, 'click', 'button[type="submit"]', None, True, 10000, 0, None),
        ('xero_login', 7, 'wait_for_selector', '[data-testid="xero-dashboard"]', None, True, 15000, 0, None),
    ]
    
    # bank_reconciliation steps (9 steps)
    bank_reconciliation_steps = [
        ('bank_reconciliation', 1, 'navigate', None, 'https://go.xero.com/Bank/BankAccounts.aspx', True, 15000, 0, None),
        ('bank_reconciliation', 2, 'click', 'text=Mettle', None, True, 10000, 0, None),
        ('bank_reconciliation', 3, 'click', 'button:has-text("Reconcile")', None, True, 10000, 0, None),
        ('bank_reconciliation', 4, 'find_transaction', 'text={{amount}}', None, False, 15000, 0, 'scroll if not visible'),
        ('bank_reconciliation', 5, 'check_existing_match', '[data-testid="match-tab"]', None, True, 5000, 0, None),
        ('bank_reconciliation', 6, 'click', 'button:has-text("Create")', None, True, 5000, 0, None),
        ('bank_reconciliation', 7, 'fill', 'input[name="who"]', '{{vendor_name}}', False, 5000, 0, None),
        ('bank_reconciliation', 8, 'fill', 'input[name="what"]', '{{account_code}}', False, 5000, 0, None),
        ('bank_reconciliation', 9, 'click', 'button:has-text("OK")', None, True, 10000, 0, None),
    ]
    
    all_steps = xero_login_steps + bank_reconciliation_steps
    
    for step_data in all_steps:
        flow_name = step_data[0]
        step_number = step_data[1]
        action = step_data[2]
        selector = step_data[3]
        value = step_data[4]
        milestone = step_data[5]
        timeout = step_data[6]
        retry = step_data[7]
        condition = step_data[8]
        stmt = sa.text(
            "INSERT INTO step_definitions (flow_name, step_number, action, selector, value, milestone, timeout, retry_count, condition, created_at, updated_at) "
            "VALUES (:flow_name, :step_number, :action, :selector, :value, :milestone, :timeout, :retry_count, :condition, :created_at, :updated_at)"
        )
        stmt = stmt.bindparams(
            flow_name=flow_name,
            step_number=step_number,
            action=action,
            selector=selector,
            value=value,
            milestone=milestone,
            timeout=timeout,
            retry_count=retry,
            condition=condition,
            created_at=now,
            updated_at=now,
        )
        op.execute(stmt)


def downgrade():
    # Remove columns from tasks table
    op.drop_column('tasks', 'screenshot_urls')
    op.drop_column('tasks', 'execution_timeline')
    op.drop_column('tasks', 'executor_type')
    
    # Remove index
    op.drop_index('ix_tasks_executor_type', table_name='tasks')
    
    # Drop step_definitions table
    op.drop_table('step_definitions')