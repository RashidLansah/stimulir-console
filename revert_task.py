#!/usr/bin/env python3
"""Revert task from bookkeeping back to invoice type using direct connection."""

import psycopg2
from psycopg2.extras import RealDictCursor

TASK_ID = "2a8fc0a7-e40b-4038-9fdd-f5292081aa86"

# Database connection (Supabase direct)
conn = psycopg2.connect(
    host="db.obccniiozoncjzsvtbnj.supabase.co",
    port=5432,
    database="postgres",
    user="postgres",
    password="9n3D?!&#pi*H3bC"
)

cursor = conn.cursor(cursor_factory=RealDictCursor)

# First, check current state
cursor.execute("""
    SELECT id, task_type, status, attempt_count, leased_by, extracted_data
    FROM tasks 
    WHERE id = %s::uuid
""", (TASK_ID,))

task = cursor.fetchone()

if not task:
    print(f"Task {TASK_ID} not found")
    conn.close()
    exit(1)

print(f"Current task state:")
print(f"  ID: {task['id']}")
print(f"  Type: {task['task_type']}")
print(f"  Status: {task['status']}")
print(f"  Attempt count: {task['attempt_count']}")
print(f"  Leased by: {task['leased_by']}")

# Update task
cursor.execute("""
    UPDATE tasks 
    SET 
        task_type = 'invoice',
        status = 'pending',
        attempt_count = 0,
        lease_id = NULL,
        leased_by = NULL,
        leased_at = NULL,
        lease_expires_at = NULL,
        last_attempt_at = NULL
    WHERE id = %s::uuid
    RETURNING id, task_type, status, attempt_count
""", (TASK_ID,))

result = cursor.fetchone()
conn.commit()

print(f"\n✓ Task reverted successfully!")
print(f"  New Type: {result['task_type']}")
print(f"  New Status: {result['status']}")
print(f"  Attempt count: {result['attempt_count']}")

cursor.close()
conn.close()
