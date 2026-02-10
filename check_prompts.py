#!/usr/bin/env python3
"""Check what prompts are in the database."""

import asyncio
import httpx

SUPABASE_URL = "https://obccniiozoncjzsvtbnj.supabase.co"
SUPABASE_KEY = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6Im9iY2NuaWlvem9uY2p6c3Z0Ym5qIiwicm9sZSI6InNlcnZpY2Vfcm9sZSIsImlhdCI6MTc2MDIwMjI1NSwiZXhwIjoyMDc1Nzc4MjU1fQ.7zrdiH_gsgUK1HJh86-U0EqkenCTdPNvOZoQtyvcj8A"

async def check_prompts():
    async with httpx.AsyncClient() as client:
        response = await client.get(
            f"{SUPABASE_URL}/rest/v1/prompts",
            headers={
                "apikey": SUPABASE_KEY,
                "Authorization": f"Bearer {SUPABASE_KEY}",
            },
        )
        print(f"Status: {response.status_code}")
        data = response.json()
        for p in data:
            if "bookkeeper" in p.get("key", ""):
                print(f"\nKey: {p.get('key')}")
                content = p.get("content", "")[:500]
                print(f"Content: {content}...")

asyncio.run(check_prompts())