#!/usr/bin/env python3
"""Check detailed task status."""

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

# Check the specific task
task_id = "b19d7c43-bbbb-4d8e-a2a8-bdb7c84eb14b"

cursor.execute("""
    SELECT id, task_type, status, attempt_count, max_attempts, leased_by, 
           lease_expires_at, extracted_data, created_at, completed_at
    FROM tasks 
    WHERE id = %s::uuid
""", (task_id,))

task = cursor.fetchone()

if task:
    print(f"Task Detail: {task['id']}")
    print(f"=" * 60)
    print(f"Type: {task['task_type']}")
    print(f"Status: {task['status']}")
    print(f"Attempt: {task['attempt_count']} / {task['max_attempts']}")
    print(f"Leased by: {task['leased_by']}")
    print(f"Lease expires: {task['lease_expires_at']}")
    print(f"Created: {task['created_at']}")
    print(f"Completed: {task['completed_at']}")
    print()
    
    if task['extracted_data']:
        data = task['extracted_data']
        print("Extracted Data:")
        print(f"  Vendor: {data.get('vendor_name', 'N/A')}")
        print(f"  Amount: {data.get('amount', 'N/A')} {data.get('currency', '')}")
        print(f"  Description: {data.get('description', 'N/A')}")
        print(f"  Reference: {data.get('reference', 'N/A')}")
        print()
        print(f"Bookkeeper Success: {data.get('bookkeeper_success', 'N/A')}")
        print(f"Bookkeeper Error: {data.get('bookkeeper_error', 'None')}")
        print(f"Bookkeeper Processed At: {data.get('bookkeeper_processed_at', 'N/A')}")
        print()
        
        be = data.get('bookkeeper_result', {})
        if be:
            print("Bookkeeper Result:")
            print(json.dumps(be, indent=2))
else:
    print("Task not found")

cursor.close()
conn.close()
