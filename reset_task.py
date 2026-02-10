#!/usr/bin/env python3
"""Reset task for bookkeeper testing."""

import asyncio
import httpx

SUPABASE_URL = "https://obccniiozoncjzsvtbnj.supabase.co"
SUPABASE_KEY = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6Im9iY2NuaWlvem9uY2p6c3Z0Ym5qIiwicm9sZSI6InNlcnZpY2Vfcm9sZSIsImlhdCI6MTc2MDIwMjI1NSwiZXhwIjoyMDc1Nzc4MjU1fQ.7zrdiH_gsgUK1HJh86-U0EqkenCTdPNvOZoQtyvcj8A"

async def reset_task():
    task_id = "2a8fc0a7-e40b-4038-9fdd-f5292081aa86"
    
    async with httpx.AsyncClient() as client:
        response = await client.patch(
            f"{SUPABASE_URL}/rest/v1/tasks?id=eq.{task_id}",
            json={
                "status": "bookkeeping",
                "attempt_count": 0,
                "leased_by": None,
                "task_type": "bookkeeping",
            },
            headers={
                "apikey": SUPABASE_KEY,
                "Authorization": f"Bearer {SUPABASE_KEY}",
                "Content-Type": "application/json",
            },
        )
        print(f"Status: {response.status_code}")
        print(f"Response: {response.text}")

asyncio.run(reset_task())