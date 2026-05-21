"""Idempotent operator CLI: provision the 8 ``hybrie_*`` features in
Autumn billing, and optionally create the priced ``hybrie-mi-metered``
plan that bundles them.

Lives at ``scripts/autumn_provision_hybrie.py`` so it ships with the
repo alongside ``backfill_hybrie_meter.py`` / ``seed_mock_usage.py``.

The 8 features mirror ``app.services.hybrie_meter.ALL_FEATURE_IDS``
exactly — the script imports that tuple directly so the meter and the
provisioner never drift. Re-running the script is a no-op once a
feature/plan exists with the same id (idempotent by ``feature_id`` /
``plan_id`` lookup against ``GET /features`` and ``GET /plans``).

Dev vs prod
-----------

Autumn (like Stripe) ships separate keys per environment. The operator
runs this script twice — once with the dev key, once with the live key:

    AUTUMN_SECRET_KEY=am_test_xxx \\
        python scripts/autumn_provision_hybrie.py --create-plan
    AUTUMN_SECRET_KEY=am_live_xxx \\
        python scripts/autumn_provision_hybrie.py --create-plan

Or set both in your shell and pick with ``--env``:

    AUTUMN_SECRET_KEY_DEV=am_test_xxx \\
    AUTUMN_SECRET_KEY_LIVE=am_live_xxx \\
        python scripts/autumn_provision_hybrie.py --env dev --create-plan
        python scripts/autumn_provision_hybrie.py --env prod --create-plan

The script prints which key prefix it picked at startup so you can
verify you're hitting the intended Autumn environment.

CLI surface
-----------

  # Print the 8 features + the plan body without touching Autumn.
  # Works on a machine with no .env / AUTUMN_SECRET_KEY configured.
  python scripts/autumn_provision_hybrie.py --dry-run --create-plan

  # Create just the 8 features (default — operator does plan pricing
  # approval in the Autumn dashboard).
  AUTUMN_SECRET_KEY=am_test_xxx python scripts/autumn_provision_hybrie.py

  # Also create the priced add-on plan with the default 1:1 pence rate.
  AUTUMN_SECRET_KEY=am_test_xxx python scripts/autumn_provision_hybrie.py \\
      --create-plan

  # Override the plan id / pence rate (e.g., 1.5x markup on cost).
  python scripts/autumn_provision_hybrie.py \\
      --create-plan --plan-id hybrie-mi-metered-2026q3 \\
      --pence-rate-per-unit 0.015 --verbose

Exit code is 0 even when nothing was created (idempotent: safe to
schedule as a cron/CI smoke run).
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

# ── sys.path bootstrap ────────────────────────────────────────────────
# Same trick as scripts/backfill_hybrie_meter.py — this script lives at
# <repo>/scripts/ but needs to import ``app.*`` from <repo>/backend.
# Real imports happen lazily inside the non-dry-run code path so
# ``--help`` and ``--dry-run`` still work on a machine with no ``.env``.
_REPO_ROOT = Path(__file__).resolve().parent.parent
_BACKEND_DIR = _REPO_ROOT / "backend"
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))


# ── logging ──────────────────────────────────────────────────────────
# All progress + per-call diagnostics go to stderr; stdout is reserved
# for the final summary table so the operator can pipe to grep/jq.
logging.basicConfig(
    stream=sys.stderr,
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("autumn_provision_hybrie")


# ── feature catalogue (kept in sync via hybrie_meter import) ─────────
# Source of truth for the 8 ids is ``app.services.hybrie_meter`` — we
# only define the *display* metadata here. Anything that touches Autumn
# the wrong way (wrong id, missing one) lights up in the meter immediately.
#
# ``consumable: true``  → counter resets on the billing cycle. Used for
#                         all per-unit metered features that customers
#                         see as "X tokens consumed this month".
# ``consumable: false`` → billable counter that Autumn tracks for
#                         invoicing. We tag ``hybrie_cost_pence`` here
#                         because that's the priced one — the rest are
#                         telemetry quotas.
_FEATURE_DISPLAY: dict[str, dict[str, Any]] = {
    "hybrie_input_tokens": {
        "name": "HybrIE input tokens",
        "consumable": True,
        "display": {"singular": "Input token", "plural": "Input tokens"},
    },
    "hybrie_output_tokens": {
        "name": "HybrIE output tokens",
        "consumable": True,
        "display": {"singular": "Output token", "plural": "Output tokens"},
    },
    "hybrie_cached_tokens": {
        "name": "HybrIE cached tokens",
        "consumable": True,
        "display": {"singular": "Cached token", "plural": "Cached tokens"},
    },
    "hybrie_voice_minutes": {
        "name": "HybrIE voice minutes",
        # Encoded as integer thousandths (1 min → 1000) by the meter so
        # Autumn's int-only ``value`` field can carry sub-minute usage.
        "consumable": True,
        "display": {"singular": "Voice minute (mille)", "plural": "Voice minutes (mille)"},
    },
    "hybrie_cost_pence": {
        "name": "HybrIE inference cost (pence)",
        # The only billable counter — Autumn's per-unit price is applied
        # to this feature in the plan items below.
        "consumable": False,
        "display": {"singular": "Penny of HybrIE cost", "plural": "Pence of HybrIE cost"},
    },
    "hybrie_mi_requests": {
        "name": "HybrIE Managed Inference requests",
        "consumable": True,
        "display": {"singular": "MI request", "plural": "MI requests"},
    },
    "hybrie_byok_requests": {
        "name": "HybrIE BYOK requests",
        "consumable": True,
        "display": {"singular": "BYOK request", "plural": "BYOK requests"},
    },
    "hybrie_byoc_requests": {
        "name": "HybrIE BYOC requests",
        "consumable": True,
        "display": {"singular": "BYOC request", "plural": "BYOC requests"},
    },
}


# ── results aggregator ───────────────────────────────────────────────
@dataclass(slots=True)
class ProvisionResult:
    created_features: list[str] = field(default_factory=list)
    skipped_features: list[str] = field(default_factory=list)
    failed_features: list[str] = field(default_factory=list)
    created_plan: bool = False
    skipped_plan: bool = False
    failed_plan: bool = False
    plan_id: str | None = None


# ── env / key resolution ─────────────────────────────────────────────
def _resolve_secret_key(
    *,
    env_arg: str | None,
) -> tuple[str, str]:
    """Pick the right Autumn key for the requested environment.

    Returns ``(secret_key, source_label)``. The source_label is
    human-readable for the startup banner — e.g. ``AUTUMN_SECRET_KEY_DEV``.

    Resolution order when ``--env`` is set:
      1. ``AUTUMN_SECRET_KEY_DEV`` / ``AUTUMN_SECRET_KEY_LIVE`` env vars
      2. ``AUTUMN_SECRET_KEY`` (fallback)

    When ``--env`` is not set: just ``AUTUMN_SECRET_KEY``.
    """
    if env_arg == "dev":
        candidate = os.environ.get("AUTUMN_SECRET_KEY_DEV")
        if candidate:
            return candidate.strip(), "AUTUMN_SECRET_KEY_DEV"
    elif env_arg == "prod":
        candidate = os.environ.get("AUTUMN_SECRET_KEY_LIVE")
        if candidate:
            return candidate.strip(), "AUTUMN_SECRET_KEY_LIVE"
    fallback = os.environ.get("AUTUMN_SECRET_KEY") or ""
    return fallback.strip(), "AUTUMN_SECRET_KEY"


def _mask_key(key: str) -> str:
    """Return ``abcdefgh...`` so we can confirm env without leaking the key."""
    if not key:
        return "<unset>"
    if len(key) <= 8:
        return key[:2] + "..."
    return key[:8] + "..."


# ── Autumn list-response unwrap (mirrors AutumnService.list_products) ─
def _unwrap_list(response: dict[str, Any], *, key_aliases: tuple[str, ...]) -> list[dict[str, Any]]:
    """Tolerant list extraction matching ``AutumnService.list_products``.

    Autumn historically returned ``{ "data": { "list": [...] } }`` for
    some endpoints and ``{ "list": [...] }`` for others. Probe ``data``
    first, then look for any alias on either level.
    """
    data_obj = response.get("data")
    if isinstance(data_obj, list):
        return [item for item in data_obj if isinstance(item, dict)]
    if isinstance(data_obj, dict):
        response = data_obj
    for alias in ("list", *key_aliases):
        raw = response.get(alias)
        if isinstance(raw, list):
            return [item for item in raw if isinstance(item, dict)]
    return []


# ── payload builders ─────────────────────────────────────────────────
def _build_feature_payload(feature_id: str) -> dict[str, Any]:
    spec = _FEATURE_DISPLAY[feature_id]
    return {
        "feature_id": feature_id,
        "name": spec["name"],
        "type": "metered",
        "consumable": spec["consumable"],
        "display": spec["display"],
    }


def _build_plan_payload(
    *,
    plan_id: str,
    plan_name: str,
    pence_rate_per_unit: float,
    feature_ids: tuple[str, ...],
) -> dict[str, Any]:
    """Compose the plan body for ``POST /plans.create``.

    The 7 non-billable telemetry features ride along as quota-tracked
    items (``included: 0`` + monthly reset). The 8th, ``hybrie_cost_pence``,
    carries the per-unit price the customer is actually billed against.
    """
    telemetry_only = [fid for fid in feature_ids if fid != "hybrie_cost_pence"]
    items: list[dict[str, Any]] = [
        {
            "feature_id": fid,
            "included": 0,
            "reset": {"interval": "month"},
        }
        for fid in telemetry_only
    ]
    items.append(
        {
            "feature_id": "hybrie_cost_pence",
            "included": 0,
            "reset": {"interval": "month"},
            "price": {
                "amount": float(pence_rate_per_unit),
                "interval": "month",
                "billing_units": 1,
                "billing_method": "usage_based",
            },
        }
    )
    return {
        "plan_id": plan_id,
        "name": plan_name,
        "description": (
            "Per-request metered HybrIE inference for Managed Inference "
            "customers. Token + cost telemetry from the Stimulir Console feed."
        ),
        "group": "hybrie",
        "add_on": True,             # Add-on to the base console plan
        "auto_enable": False,       # Operator opts customers in explicitly
        "items": items,
    }


# ── Autumn helpers (use _request directly per advisor) ───────────────
async def _list_existing_feature_ids(verbose: bool) -> set[str]:
    """GET /features → set of feature_ids already provisioned in Autumn."""
    from app.services.autumn import autumn_service

    if verbose:
        logger.info("autumn: GET /features")
    response = await autumn_service._request("GET", "/features")  # noqa: SLF001
    items = _unwrap_list(response, key_aliases=("features",))
    if verbose:
        logger.info("autumn: GET /features → %d existing features", len(items))
    out: set[str] = set()
    for item in items:
        fid = item.get("feature_id") or item.get("id")
        if isinstance(fid, str) and fid:
            out.add(fid)
    return out


async def _list_existing_plan_ids(verbose: bool) -> set[str]:
    """GET /plans → set of plan_ids already provisioned in Autumn."""
    from app.services.autumn import autumn_service

    if verbose:
        logger.info("autumn: GET /plans")
    response = await autumn_service._request("GET", "/plans")  # noqa: SLF001
    items = _unwrap_list(response, key_aliases=("plans", "products"))
    if verbose:
        logger.info("autumn: GET /plans → %d existing plans", len(items))
    out: set[str] = set()
    for item in items:
        pid = item.get("plan_id") or item.get("id") or item.get("product_id")
        if isinstance(pid, str) and pid:
            out.add(pid)
    return out


async def _create_feature(payload: dict[str, Any], *, verbose: bool) -> None:
    from app.services.autumn import autumn_service

    if verbose:
        logger.info("autumn: POST /features.create feature_id=%s", payload["feature_id"])
    response = await autumn_service._request(  # noqa: SLF001
        "POST", "/features.create", json_body=payload
    )
    if verbose:
        logger.info("autumn: POST /features.create → %s", response)


async def _create_plan(payload: dict[str, Any], *, verbose: bool) -> None:
    from app.services.autumn import autumn_service

    if verbose:
        logger.info(
            "autumn: POST /plans.create plan_id=%s items=%d",
            payload["plan_id"],
            len(payload["items"]),
        )
    response = await autumn_service._request("POST", "/plans.create", json_body=payload)  # noqa: SLF001
    if verbose:
        logger.info("autumn: POST /plans.create → %s", response)


# ── orchestration ────────────────────────────────────────────────────
async def _provision_features(
    *,
    feature_ids: tuple[str, ...],
    verbose: bool,
    result: ProvisionResult,
) -> None:
    existing = await _list_existing_feature_ids(verbose=verbose)
    for fid in feature_ids:
        if fid in existing:
            result.skipped_features.append(fid)
            logger.info("feature %s already exists — skipping", fid)
            continue
        payload = _build_feature_payload(fid)
        try:
            await _create_feature(payload, verbose=verbose)
        except Exception as exc:  # noqa: BLE001
            # One feature failing should not abort the rest; the operator
            # can re-run the script after fixing the underlying issue.
            logger.exception("feature %s: create failed — continuing", fid)
            result.failed_features.append(fid)
            continue
        result.created_features.append(fid)
        logger.info("feature %s: created", fid)


async def _provision_plan(
    *,
    plan_id: str,
    plan_name: str,
    pence_rate_per_unit: float,
    feature_ids: tuple[str, ...],
    verbose: bool,
    result: ProvisionResult,
) -> None:
    result.plan_id = plan_id
    existing = await _list_existing_plan_ids(verbose=verbose)
    if plan_id in existing:
        result.skipped_plan = True
        logger.info("plan %s already exists — skipping", plan_id)
        return
    payload = _build_plan_payload(
        plan_id=plan_id,
        plan_name=plan_name,
        pence_rate_per_unit=pence_rate_per_unit,
        feature_ids=feature_ids,
    )
    try:
        await _create_plan(payload, verbose=verbose)
    except Exception:  # noqa: BLE001
        logger.exception("plan %s: create failed", plan_id)
        result.failed_plan = True
        return
    result.created_plan = True
    logger.info("plan %s: created (rate=%.4f/unit on hybrie_cost_pence)", plan_id, pence_rate_per_unit)


def _print_dry_run_plan(
    *,
    feature_ids: tuple[str, ...],
    create_plan: bool,
    plan_id: str,
    plan_name: str,
    pence_rate_per_unit: float,
    verbose: bool,
) -> None:
    """Render the JSON bodies the script would POST. No Autumn import — so
    this works without ``AUTUMN_SECRET_KEY`` configured.
    """
    import json

    print()
    print("  ── autumn_provision_hybrie (dry-run) ──")
    print(f"  Would create {len(feature_ids)} features:")
    for fid in feature_ids:
        payload = _build_feature_payload(fid)
        print(f"    POST /features.create  {fid}")
        if verbose:
            print("      " + json.dumps(payload, indent=2).replace("\n", "\n      "))
    if create_plan:
        payload = _build_plan_payload(
            plan_id=plan_id,
            plan_name=plan_name,
            pence_rate_per_unit=pence_rate_per_unit,
            feature_ids=feature_ids,
        )
        print(f"  Would create plan: POST /plans.create  {plan_id}")
        print(f"    items: {len(payload['items'])} (priced: hybrie_cost_pence @ {pence_rate_per_unit}/unit)")
        if verbose:
            print("      " + json.dumps(payload, indent=2).replace("\n", "\n      "))
    print()


def _print_summary(result: ProvisionResult) -> None:
    """Stdout summary — pipeable to logs."""
    print()
    print("  ── autumn_provision_hybrie summary ──")
    print(f"  Features created   : {len(result.created_features)}")
    if result.created_features:
        for fid in result.created_features:
            print(f"      + {fid}")
    print(f"  Features skipped   : {len(result.skipped_features)} (already existed)")
    if result.skipped_features:
        for fid in result.skipped_features:
            print(f"      = {fid}")
    if result.failed_features:
        print(f"  Features FAILED    : {len(result.failed_features)}")
        for fid in result.failed_features:
            print(f"      ! {fid}")
    if result.plan_id is not None:
        if result.created_plan:
            print(f"  Plan created       : yes ({result.plan_id})")
        elif result.skipped_plan:
            print(f"  Plan created       : no — {result.plan_id} already exists")
        elif result.failed_plan:
            print(f"  Plan created       : FAILED ({result.plan_id})")
        else:
            print(f"  Plan created       : skipped ({result.plan_id})")
    else:
        print("  Plan created       : not requested (use --create-plan)")
    # ── operator next-step note ──
    # Register the Autumn webhook so newly-attached HybrIE plans auto-mint
    # a License row in the console. The path matches the FastAPI endpoint
    # in ``backend/app/api/v1/billing.py``. Operator substitutes their
    # actual API origin (or relies on ``BACKEND_PUBLIC_ORIGIN`` in the
    # backend ``.env``).
    print()
    print("  Next: register Autumn webhook under Dashboard -> Webhooks -> Add endpoint")
    print("    URL: <BACKEND_PUBLIC_ORIGIN>/api/v1/billing/webhooks/autumn")
    print("    Example (prod): https://api.stimulir.com/api/v1/billing/webhooks/autumn")
    print("    Example (dev) : http://localhost:8000/api/v1/billing/webhooks/autumn")
    print("    Event filter  : customer.products.updated")
    print("    Then copy the signing secret into AUTUMN_WEBHOOK_SECRET (backend env).")
    print()


# ── CLI ──────────────────────────────────────────────────────────────
def _parse_args(argv: Iterable[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Provision the 8 hybrie_* features in Autumn and optionally "
            "create the priced hybrie-mi-metered add-on plan. Idempotent: "
            "already-existing features/plans are skipped."
        ),
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help=(
            "Print the JSON bodies that would be POSTed to Autumn and exit. "
            "Works without AUTUMN_SECRET_KEY configured."
        ),
    )
    parser.add_argument(
        "--create-plan",
        action="store_true",
        help=(
            "Also create the priced add-on plan (default: features only, "
            "operator does pricing approval in the Autumn dashboard)."
        ),
    )
    parser.add_argument(
        "--plan-id",
        type=str,
        default="hybrie-mi-metered",
        help="Override the plan id (default: hybrie-mi-metered).",
    )
    parser.add_argument(
        "--plan-name",
        type=str,
        default="HybrIE Managed Inference (metered)",
        help='Override the plan display name.',
    )
    parser.add_argument(
        "--pence-rate-per-unit",
        type=float,
        default=0.01,
        help=(
            "GBP price per unit of hybrie_cost_pence. Default 0.01 = "
            "1:1 (we already convert cost_gbp → pence in the meter, so "
            "1 pence emitted is billed as 1 pence)."
        ),
    )
    parser.add_argument(
        "--env",
        choices=["dev", "prod"],
        default=None,
        help=(
            "Pick AUTUMN_SECRET_KEY_DEV or AUTUMN_SECRET_KEY_LIVE from env "
            "if present. Falls back to AUTUMN_SECRET_KEY otherwise."
        ),
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Print each Autumn HTTP call + response.",
    )
    return parser.parse_args(argv if argv is None else list(argv))


async def main_async(args: argparse.Namespace) -> int:
    # Resolve the 8 ids from the meter so we never drift from what we
    # actually report at runtime. Lazy import (still cheap — no DB) so
    # --help works without the backend env set.
    from app.services.hybrie_meter import ALL_FEATURE_IDS

    feature_ids = tuple(ALL_FEATURE_IDS)
    # Defensive: the display table and the meter must agree on every id.
    missing = [fid for fid in feature_ids if fid not in _FEATURE_DISPLAY]
    if missing:
        raise SystemExit(
            f"hybrie_meter exposes feature_ids not in _FEATURE_DISPLAY: {missing}. "
            "Add display metadata to autumn_provision_hybrie.py."
        )

    if args.dry_run:
        # Dry-run never touches Autumn — and never imports autumn_service
        # — so the operator can run this on a clean machine.
        _print_dry_run_plan(
            feature_ids=feature_ids,
            create_plan=args.create_plan,
            plan_id=args.plan_id,
            plan_name=args.plan_name,
            pence_rate_per_unit=args.pence_rate_per_unit,
            verbose=args.verbose,
        )
        return 0

    # Live path — resolve the key, push it into the singleton, then go.
    secret_key, key_source = _resolve_secret_key(env_arg=args.env)
    if not secret_key:
        raise SystemExit(
            "No Autumn API key resolved. Set AUTUMN_SECRET_KEY (or "
            "AUTUMN_SECRET_KEY_DEV / AUTUMN_SECRET_KEY_LIVE with --env)."
        )

    logger.info(
        "autumn_provision_hybrie starting env=%s key=%s (source=%s) create_plan=%s",
        args.env or "<default>",
        _mask_key(secret_key),
        key_source,
        args.create_plan,
    )

    # Mutate the autumn_service singleton in place. The advisor flagged
    # this: AutumnService.__init__ snapshots settings.AUTUMN_SECRET_KEY
    # into self.secret_key at import time, so simply setting
    # os.environ["AUTUMN_SECRET_KEY"] *after* the import is a no-op.
    from app.services.autumn import autumn_service

    autumn_service.secret_key = secret_key

    result = ProvisionResult()
    await _provision_features(
        feature_ids=feature_ids,
        verbose=args.verbose,
        result=result,
    )

    if args.create_plan:
        await _provision_plan(
            plan_id=args.plan_id,
            plan_name=args.plan_name,
            pence_rate_per_unit=args.pence_rate_per_unit,
            feature_ids=feature_ids,
            verbose=args.verbose,
            result=result,
        )

    _print_summary(result)

    # Exit non-zero only on hard failures so a clean re-run-as-cron
    # still reports green when everything's already provisioned.
    if result.failed_features or result.failed_plan:
        return 1
    return 0


def main(argv: Iterable[str] | None = None) -> int:
    args = _parse_args(argv)
    try:
        return asyncio.run(main_async(args))
    except SystemExit:
        raise
    except KeyboardInterrupt:
        logger.warning("interrupted")
        return 130
    except Exception:  # noqa: BLE001
        logger.exception("autumn_provision_hybrie failed")
        return 1


if __name__ == "__main__":
    sys.exit(main())
