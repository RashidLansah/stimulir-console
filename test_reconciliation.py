#!/usr/bin/env python3
"""Test reconciliation task with stored cookies."""

import psycopg2
from psycopg2.extras import RealDictCursor
from datetime import datetime
import json
import requests

# Create a test reconciliation task
conn = psycopg2.connect(
    host="db.obccniiozoncjzsvtbnj.supabase.co",
    port=5432,
    database="postgres",
    user="postgres",
    password="9n3D?!&#pi*H3bC"
)
cursor = conn.cursor(cursor_factory=RealDictCursor)

business_profile_id = "24c7a1f8-485e-4053-ad69-5adacc95e6d1"

# Check if there's already a pending bookkeeping task
cursor.execute("""
    SELECT id, status, extracted_data
    FROM tasks 
    WHERE task_type = 'bookkeeping' 
    AND status IN ('bookkeeping', 'pending')
    ORDER BY created_at DESC
    LIMIT 5
""")
pending_tasks = cursor.fetchall()

if pending_tasks:
    print(f"Found {len(pending_tasks)} pending bookkeeping tasks:")
    for t in pending_tasks:
        print(f"  {t['id']} - {t['status']}")
        data = t['extracted_data'] or {}
        print(f"    Vendor: {data.get('vendor_name', 'N/A')}")
        print(f"    Amount: {data.get('amount', 'N/A')} {data.get('currency', '')}")
else:
    print("No pending bookkeeping tasks found")
    print("\nChecking failed tasks from today...")
    
    cursor.execute("""
        SELECT id, status, attempt_count, extracted_data
        FROM tasks 
        WHERE task_type = 'bookkeeping' 
        AND status = 'failed'
        AND created_at > NOW() - INTERVAL '24 hours'
        ORDER BY created_at DESC
        LIMIT 5
    """)
    failed_tasks = cursor.fetchall()
    
    if failed_tasks:
        print(f"\nFound {len(failed_tasks)} failed bookkeeping tasks:")
        for t in failed_tasks:
            print(f"\n  {t['id']} - Attempts: {t['attempt_count']}/3")
            data = t['extracted_data'] or {}
            print(f"    Vendor: {data.get('vendor_name', 'N/A')}")
            print(f"    Amount: {data.get('amount', 'N/A')} {data.get('currency', '')}")
            print(f"    Description: {data.get('description', 'N/A')}")
            
            # Reset this task for testing
            reset = input(f"\n  Reset task {str(t['id'])[:8]}... for testing? (y/n): ")
            if reset.lower() == 'y':
                cursor.execute("""
                    UPDATE tasks 
                    SET status = 'bookkeeping', 
                        attempt_count = 0,
                        lease_id = NULL,
                        leased_by = NULL,
                        leased_at = NULL,
                        lease_expires_at = NULL
                    WHERE id = %s::uuid
                """, (str(t['id']),))
                conn.commit()
                print(f"  ✓ Task reset to 'bookkeeping' status")
                
                # Trigger the event
                event_response = requests.post(
                    "http://localhost:8080/events",
                    json={
                        "name": "reconciliation.bookkeeping_needed",
                        "data": {
                            "task_id": str(t['id']),
                            "business_profile_id": business_profile_id
                        }
                    }
                )
                print(f"  Event triggered: {event_response.status_code}")
                if event_response.status_code == 200:
                    result = event_response.json()
                    print(f"  Run ID: {result.get('run_ids', ['N/A'])[0]}")
                break

cursor.close()
conn.close()
