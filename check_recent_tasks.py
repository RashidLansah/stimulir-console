#!/usr/bin/env python3
"""Check recent bookkeeping tasks."""

import psycopg2
from psycopg2.extras import RealDictCursor

# Database connection (Supabase direct)
conn = psycopg2.connect(
    host="db.obccniiozoncjzsvtbnj.supabase.co",
    port=5432,
    database="postgres",
    user="postgres",
    password="9n3D?!&#pi*H3bC"
)

cursor = conn.cursor(cursor_factory=RealDictCursor)

# Find recent bookkeeping tasks (last 24 hours)
cursor.execute("""
    SELECT id, task_type, status, attempt_count, leased_by, lease_expires_at, 
           extracted_data, created_at, completed_at
    FROM tasks 
    WHERE task_type = 'bookkeeping'
    AND created_at > NOW() - INTERVAL '24 hours'
    ORDER BY created_at DESC
    LIMIT 10
""")

tasks = cursor.fetchall()

print(f"Found {len(tasks)} recent bookkeeping tasks (last 24h):\n")

for task in tasks:
    print(f"Task ID: {task['id']}")
    print(f"  Status: {task['status']}")
    print(f"  Attempt: {task['attempt_count']}")
    print(f"  Leased by: {task['leased_by']}")
    print(f"  Created: {task['created_at']}")
    
    if task['extracted_data']:
        data = task['extracted_data']
        print(f"  Vendor: {data.get('vendor_name', 'N/A')}")
        print(f"  Amount: {data.get('amount', 'N/A')} {data.get('currency', '')}")
        print(f"  Bookkeeper success: {data.get('bookkeeper_success', 'N/A')}")
        if data.get('bookkeeper_error'):
            print(f"  Error: {data.get('bookkeeper_error', 'N/A')[:200]}")
        be = data.get('browserExecution')
        if be and be.get('attempts'):
            print(f"  Browser attempts: {len(be['attempts'])}")
    
    print("-" * 60)

cursor.close()
conn.close()
