#!/usr/bin/env python3
"""Check Figma bookkeeping task status."""

import psycopg2
from psycopg2.extras import RealDictCursor
import json

# Database connection (Supabase direct)
conn = psycopg2.connect(
    host="db.obccniiozoncjzsvtbnj.supabase.co",
    port=5432,
    database="postgres",
    user="postgres",
    password="9n3D?!&#pi*H3bC"
)

cursor = conn.cursor(cursor_factory=RealDictCursor)

# Find Figma task
cursor.execute("""
    SELECT id, task_type, status, attempt_count, leased_by, lease_expires_at, 
           extracted_data, created_at, completed_at
    FROM tasks 
    WHERE task_type = 'bookkeeping'
    AND extracted_data->>'vendor_name' ILIKE '%figma%'
    ORDER BY created_at DESC
    LIMIT 5
""")

tasks = cursor.fetchall()

print(f"Found {len(tasks)} Figma bookkeeping tasks:\n")

for task in tasks:
    print(f"Task ID: {task['id']}")
    print(f"  Type: {task['task_type']}")
    print(f"  Status: {task['status']}")
    print(f"  Attempt: {task['attempt_count']}")
    print(f"  Leased by: {task['leased_by']}")
    print(f"  Lease expires: {task['lease_expires_at']}")
    print(f"  Created: {task['created_at']}")
    print(f"  Completed: {task['completed_at']}")
    
    if task['extracted_data']:
        data = task['extracted_data']
        print(f"  Vendor: {data.get('vendor_name', 'N/A')}")
        print(f"  Amount: {data.get('amount', 'N/A')} {data.get('currency', '')}")
        print(f"  Bookkeeper success: {data.get('bookkeeper_success', 'N/A')}")
        print(f"  Bookkeeper error: {data.get('bookkeeper_error', 'N/A')[:200] if data.get('bookkeeper_error') else 'None'}")
        
        be = data.get('browserExecution')
        if be:
            print(f"  Browser execution attempts: {len(be.get('attempts', []))}")
    
    print()

cursor.close()
conn.close()
