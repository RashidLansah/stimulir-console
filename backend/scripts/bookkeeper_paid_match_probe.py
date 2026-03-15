#!/usr/bin/env python3
"""Local harness for the paid-match bookkeeper browser path.

Preferred workflow:
1. Export a native Xero browser session as Playwright `storage_state`, or reuse an
   existing StoredBrowserContext from the local DB.
2. Replay the exact paid-match browser step against a chosen model.

Managed-auth commands remain available, but Xero often blocks the remote browser.

Examples:
  cd backend
  source venv/bin/activate

  python scripts/bookkeeper_paid_match_probe.py run \\
    --storage-state-file /tmp/xero-storage-state.json \\
    --model zai-org/GLM-5

  python scripts/bookkeeper_paid_match_probe.py run \\
    --stored-business-profile-id <business-profile-id> \\
    --model minimax-m2.1

  python scripts/bookkeeper_paid_match_probe.py run \\
    --cookies-file /tmp/xero-cookies.json \\
    --model moonshotai/Kimi-K2.5
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

import httpx
from sqlalchemy import select


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.database import get_async_session  # noqa: E402
from app.models.browser_context import StoredBrowserContext  # noqa: E402
from app.services.bookkeeper_prompts import get_bookkeeper_prompt_async  # noqa: E402
from app.services.storage_state import convert_to_storage_state, validate_storage_state  # noqa: E402


DEFAULT_AGENT_AUTH_URL = "http://localhost:8893"
DEFAULT_BROWSER_SERVICE_URL = "http://localhost:8888"
DEFAULT_BUSINESS_PROFILE_ID = "local-paid-match-probe"
DEFAULT_OUTPUT_DIR = ROOT.parent / "output" / "bookkeeper-paid-match"


def _default_task_data(
    *,
    vendor: str,
    amount: float,
    currency: str,
    description: str,
    transaction_date: str,
    reference: str,
    account_code: str,
    provider_record_id: Optional[str],
    payment_record_id: Optional[str],
) -> Dict[str, Any]:
    accounting_publish: Dict[str, Any] = {
        "status": "published",
        "provider": "xero",
        "provider_record_id": provider_record_id or "probe-invoice-id",
        "payment": {
            "status": "paid",
            "provider_record_id": payment_record_id or "probe-payment-id",
        },
    }
    return {
        "id": str(uuid.uuid4()),
        "task_type": "bookkeeping",
        "extracted_data": {
            "vendor_name": vendor,
            "amount": amount,
            "currency": currency,
            "description": description,
            "transaction_date": transaction_date,
            "reference": reference,
            "account_code": account_code,
            "bookkeeper_terminal_state": "published_api_pending_browser_reconciliation",
            "accounting_publish": accounting_publish,
        },
    }


def _load_storage_state(path: Path) -> Dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(payload, dict) and "storage_state" in payload and isinstance(payload["storage_state"], dict):
        return payload["storage_state"]
    if isinstance(payload, dict):
        return payload
    raise ValueError(f"Unsupported storage_state payload in {path}")


def _load_cookies(path: Path) -> list[dict[str, Any]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(payload, dict) and isinstance(payload.get("cookies"), list):
        return payload["cookies"]
    if isinstance(payload, list):
        return payload
    raise ValueError(f"Unsupported cookies payload in {path}")


def _load_local_storage(path: Optional[Path]) -> list[dict[str, Any]]:
    if path is None:
        return []
    payload = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(payload, dict):
        if isinstance(payload.get("localStorage"), list):
            return payload["localStorage"]
        if isinstance(payload.get("origins"), list):
            local_storage: list[dict[str, Any]] = []
            for origin_entry in payload["origins"]:
                if not isinstance(origin_entry, dict):
                    continue
                origin = origin_entry.get("origin")
                items = origin_entry.get("localStorage")
                if not origin or not isinstance(items, list):
                    continue
                local_storage.append(
                    {
                        "origin": origin,
                        "data": {
                            str(item.get("name")): str(item.get("value"))
                            for item in items
                            if isinstance(item, dict) and item.get("name") is not None and item.get("value") is not None
                        },
                    }
                )
            return local_storage
    if isinstance(payload, list):
        return payload
    raise ValueError(f"Unsupported local storage payload in {path}")


async def _load_stored_browser_context(business_profile_id: str) -> Dict[str, Any]:
    bp_id = uuid.UUID(str(business_profile_id))
    async with get_async_session() as db:
        result = await db.execute(
            select(StoredBrowserContext).where(
                StoredBrowserContext.business_profile_id == bp_id
            )
        )
        stored = result.scalar_one_or_none()

    if not stored or not isinstance(stored.cookies, list) or not stored.cookies:
        raise ValueError(f"No StoredBrowserContext cookies found for business profile {business_profile_id}")

    return {
        "cookies": stored.cookies,
        "origins": [],
        "_source": {
            "kind": "stored_browser_context",
            "business_profile_id": business_profile_id,
            "updated_at": (stored.updated_at or stored.created_at or datetime.utcnow()).isoformat(),
            "cookie_count": len(stored.cookies),
            "domains": stored.domains or [],
        },
    }


async def _resolve_storage_state(args: argparse.Namespace) -> Dict[str, Any]:
    if args.storage_state_file:
        return _load_storage_state(Path(args.storage_state_file).resolve())

    if args.stored_business_profile_id:
        return await _load_stored_browser_context(args.stored_business_profile_id)

    if args.cookies_file:
        cookies = _load_cookies(Path(args.cookies_file).resolve())
        local_storage = _load_local_storage(
            Path(args.local_storage_file).resolve() if args.local_storage_file else None
        )
        storage_state = convert_to_storage_state(cookies, local_storage)
        is_valid, error = validate_storage_state(storage_state)
        if not is_valid:
            raise ValueError(f"Converted storage_state is invalid: {error}")
        return storage_state

    raise ValueError("One of --storage-state-file, --cookies-file, or --stored-business-profile-id is required")


async def _seed_stored_context(args: argparse.Namespace) -> int:
    if args.storage_state_file:
        storage_state = _load_storage_state(Path(args.storage_state_file).resolve())
        cookies = list(storage_state.get("cookies") or []) if isinstance(storage_state, dict) else []
    else:
        cookies = _load_cookies(Path(args.cookies_file).resolve())

    if not cookies:
        raise ValueError("No cookies found to seed into StoredBrowserContext")

    bp_id = uuid.UUID(str(args.business_profile_id))
    now = datetime.utcnow()
    domains = sorted(
        {
            str(cookie.get("domain") or "").strip()
            for cookie in cookies
            if isinstance(cookie, dict) and str(cookie.get("domain") or "").strip()
        }
    )

    async with get_async_session() as db:
        result = await db.execute(
            select(StoredBrowserContext).where(
                StoredBrowserContext.business_profile_id == bp_id
            )
        )
        stored = result.scalar_one_or_none()

        if stored:
            stored.cookies = cookies
            stored.domains = domains
            stored.user_agent = args.user_agent or stored.user_agent
            stored.updated_at = now
        else:
            stored = StoredBrowserContext(
                business_profile_id=bp_id,
                cookies=cookies,
                domains=domains,
                user_agent=args.user_agent,
            )
            db.add(stored)

        await db.commit()

    print(
        json.dumps(
            {
                "seeded": True,
                "business_profile_id": str(bp_id),
                "cookie_count": len(cookies),
                "domains": domains[:20],
            },
            indent=2,
        )
    )
    return 0


async def _start_auth(args: argparse.Namespace) -> int:
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(
            f"{args.agent_auth_url.rstrip('/')}/sessions",
            json={
                "provider": "xero",
                "business_profile_id": args.business_profile_id,
            },
        )
        response.raise_for_status()
        payload = response.json()

    print(json.dumps(payload, indent=2))
    print("\nOpen viewer_url, complete Xero login, then run complete-auth with the returned session_id.")
    return 0


async def _complete_auth(args: argparse.Namespace) -> int:
    output_dir = Path(args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    async with httpx.AsyncClient(timeout=60.0) as client:
        response = await client.post(
            f"{args.agent_auth_url.rstrip('/')}/sessions/{args.session_id}/complete"
        )
        response.raise_for_status()
        payload = response.json()

    output_path = output_dir / f"{args.session_id}.json"
    output_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(json.dumps({"output_path": str(output_path), "authenticated": payload.get("authenticated"), "final_url": payload.get("final_url")}, indent=2))
    return 0


async def _run_probe(args: argparse.Namespace) -> int:
    storage_state = await _resolve_storage_state(args)
    storage_state_source = storage_state.pop("_source", None) if isinstance(storage_state, dict) else None
    storage_cookie_count = len(storage_state.get("cookies") or []) if isinstance(storage_state, dict) else 0

    task_data = _default_task_data(
        vendor=args.vendor,
        amount=args.amount,
        currency=args.currency,
        description=args.description,
        transaction_date=args.transaction_date,
        reference=args.reference,
        account_code=args.account_code,
        provider_record_id=args.provider_record_id,
        payment_record_id=args.payment_record_id,
    )
    extracted = task_data.setdefault("extracted_data", {})
    if storage_cookie_count:
        extracted["has_stored_cookies"] = "true"
        extracted["auth_state"] = "authenticated"
        extracted["allow_login"] = "false"
        extracted["auth_policy"] = "session_only"
    else:
        extracted["has_stored_cookies"] = ""
        extracted["auth_state"] = "unknown"
        extracted["allow_login"] = "true"
        extracted["auth_policy"] = "hybrid"

    prompt = await get_bookkeeper_prompt_async("bank_reconciliation_paid_match", task_data)

    payload = {
        "task_description": prompt,
        "storage_state": storage_state,
        "extension_context": {
            "auth_state": "authenticated",
            "allow_login": False,
            "policy_block_login_xero": True,
            "expected_vendor": args.vendor,
            "expected_amount": args.amount,
            "expected_currency": args.currency,
            "expected_reference": args.reference,
            "published_paid_match_ready": True,
            "reconciliation_mode": "paid_match_ok",
            "published_provider_record_id": args.provider_record_id or "probe-invoice-id",
            "published_payment_record_id": args.payment_record_id or "probe-payment-id",
            "published_payment_status": "paid",
        },
        "task_id": args.task_id or f"probe-{uuid.uuid4()}",
        "agent_name": "bookkeeper-agent-1",
        "record_session": True,
        "include_branding": False,
        "model": args.model,
    }

    async with httpx.AsyncClient(timeout=httpx.Timeout(args.timeout_seconds)) as client:
        response = await client.post(
            f"{args.browser_service_url.rstrip('/')}/execute",
            json=payload,
        )
        response.raise_for_status()
        result = response.json()

    output_dir = Path(args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"{payload['task_id']}-{args.model.replace('/', '_')}.json"
    output_path.write_text(json.dumps({"request": payload, "response": result}, indent=2), encoding="utf-8")

    summary = {
        "output_path": str(output_path),
        "success": result.get("success"),
        "message": result.get("message"),
        "recording_url": result.get("recording_url"),
        "history_count": len(result.get("history") or []),
        "output": result.get("output"),
        "storage_state_source": storage_state_source,
    }
    print(json.dumps(summary, indent=2))
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Probe local paid-match bookkeeper flow.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    start = subparsers.add_parser("start-auth", help="Create a local Xero managed-auth session.")
    start.add_argument("--agent-auth-url", default=DEFAULT_AGENT_AUTH_URL)
    start.add_argument("--business-profile-id", default=DEFAULT_BUSINESS_PROFILE_ID)

    complete = subparsers.add_parser("complete-auth", help="Snapshot a managed-auth session.")
    complete.add_argument("--agent-auth-url", default=DEFAULT_AGENT_AUTH_URL)
    complete.add_argument("--session-id", required=True)
    complete.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR))

    seed = subparsers.add_parser("seed-stored-context", help="Upsert StoredBrowserContext from a native browser export.")
    seed.add_argument("--business-profile-id", required=True)
    seed_source = seed.add_mutually_exclusive_group(required=True)
    seed_source.add_argument("--storage-state-file", help="Playwright storage_state JSON file")
    seed_source.add_argument("--cookies-file", help="Chrome/extension cookies JSON file")
    seed.add_argument("--user-agent", default="")

    run = subparsers.add_parser("run", help="Run the paid-match browser step against a chosen model.")
    run.add_argument("--browser-service-url", default=DEFAULT_BROWSER_SERVICE_URL)
    source = run.add_mutually_exclusive_group(required=True)
    source.add_argument("--storage-state-file", help="Playwright storage_state JSON file")
    source.add_argument("--cookies-file", help="Chrome/extension cookies JSON file")
    source.add_argument("--stored-business-profile-id", help="Read StoredBrowserContext from local DB")
    run.add_argument("--local-storage-file", help="Optional localStorage JSON file to pair with --cookies-file")
    run.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR))
    run.add_argument("--model", required=True, help="Model id/alias, e.g. zai-org/GLM-5 or minimax-m2.1")
    run.add_argument("--task-id", default="")
    run.add_argument("--timeout-seconds", type=float, default=600.0)
    run.add_argument("--vendor", default="Anthropic, PBC")
    run.add_argument("--amount", type=float, default=90.0)
    run.add_argument("--currency", default="GBP")
    run.add_argument("--description", default="Claude.ai Max plan subscription")
    run.add_argument("--transaction-date", default="2025-12-25")
    run.add_argument("--reference", default="TEST-REF-2")
    run.add_argument("--account-code", default="463")
    run.add_argument("--provider-record-id", default="6338e309-38f5-4c25-abb7-5291d9976bc5")
    run.add_argument("--payment-record-id", default="7e72cb5c-f902-466e-a21d-1cf63c35ac97")

    return parser


async def _amain() -> int:
    parser = _build_parser()
    args = parser.parse_args()
    if args.command == "start-auth":
        return await _start_auth(args)
    if args.command == "complete-auth":
        return await _complete_auth(args)
    if args.command == "seed-stored-context":
        return await _seed_stored_context(args)
    if args.command == "run":
        return await _run_probe(args)
    parser.error(f"Unsupported command {args.command}")
    return 2


def main() -> int:
    return asyncio.run(_amain())


if __name__ == "__main__":
    raise SystemExit(main())
