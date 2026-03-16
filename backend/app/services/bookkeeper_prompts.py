"""Bookkeeper prompt management — loads and renders Xero automation prompts.

Follows the same pattern as research_prompts.py:
- Loads prompts from database via PromptManager
- Renders templates with task data variables
"""
import logging
import re
from typing import Any, Dict

logger = logging.getLogger(__name__)

_PROMPTS_CACHE: Dict[str, str] = {}
_CACHE_LOADED = False

# Cache Xero credentials at module load time
_XERO_CREDENTIALS_CACHED = False
_XERO_LOGIN_EMAIL: str = ""
_XERO_LOGIN_PASSWORD: str = ""

_GENERIC_STATEMENT_TOKENS = {
    "subscription",
    "invoice",
    "payment",
    "purchase",
    "card",
    "card_purchase",
    "charge",
    "spent",
    "received",
    "san",
    "francisco",
    "usa",
    "gbp",
    "usd",
    "eur",
    "max",
    "plan",
}

def _ensure_xero_credentials():
    """Ensure Xero credentials are cached. Handles pydantic-settings reload edge cases."""
    global _XERO_CREDENTIALS_CACHED, _XERO_LOGIN_EMAIL, _XERO_LOGIN_PASSWORD
    if not _XERO_CREDENTIALS_CACHED:
        try:
            from app.core.config import settings
            _XERO_LOGIN_EMAIL = getattr(settings, "XERO_LOGIN_EMAIL", "") or ""
            _XERO_LOGIN_PASSWORD = getattr(settings, "XERO_LOGIN_PASSWORD", "") or ""
            _XERO_CREDENTIALS_CACHED = True
        except Exception as e:
            logger.error(f"Failed to cache Xero credentials: {e}")


def _derive_statement_search_hint(description: str) -> str:
    """Prefer the shortest distinctive merchant token over the full statement line."""
    raw = str(description or "").strip()
    if not raw:
        return ""

    chunks = [chunk.strip() for chunk in re.split(r"[\s/|,:;()_-]+", raw) if chunk.strip()]
    preferred: list[str] = []
    for chunk in chunks:
        normalized = re.sub(r"[^a-z0-9.]+", "", chunk.lower())
        if not normalized or normalized in _GENERIC_STATEMENT_TOKENS:
            continue
        if normalized.isdigit():
            continue
        preferred.append(chunk)

    if preferred:
        first = preferred[0]
        compact = re.sub(r"[^a-z0-9]+", "", first.lower())
        if compact.endswith("ai") and compact != "ai":
            return compact[:-2]
        return compact or first.lower()

    fallback = re.sub(r"[^a-z0-9]+", " ", raw.lower()).strip()
    return (fallback.split()[0] if fallback else "").strip()


async def load_prompts_from_db(db) -> Dict[str, str]:
    """Load bookkeeper prompts from database via PromptManager."""
    global _PROMPTS_CACHE, _CACHE_LOADED

    from app.services.prompt_manager import PromptManager

    manager = PromptManager(db)
    prompts = await manager.get_all_prompts(active_only=True)
    bookkeeper_prompts = [p for p in prompts if p.key.startswith("bookkeeper_")]
    _PROMPTS_CACHE = {p.key: p.content for p in bookkeeper_prompts}
    _CACHE_LOADED = True
    logger.info(f"Loaded {len(_PROMPTS_CACHE)} bookkeeper prompts from DB")
    return _PROMPTS_CACHE


async def get_bookkeeper_prompt_async(step_name: str, task_data: Dict[str, Any]) -> str:
    """Get rendered prompt for bookkeeper step.

    Args:
        step_name: The step to get prompt for (e.g., "xero_login", "bank_reconciliation")
        task_data: Task data including extracted_data for variable substitution

    Returns:
        Rendered prompt string with variables substituted
    """
    from app.core.database import get_async_session

    _ensure_xero_credentials()

    async with get_async_session() as db:
        if not _CACHE_LOADED:
            await load_prompts_from_db(db)

        prompt_key = f"bookkeeper_{step_name}"
        prompt_content = _PROMPTS_CACHE.get(prompt_key)

        extracted_data = task_data.get("extracted_data", {})
        research = extracted_data.get("research_results", {})
        matched_inv = extracted_data.get("matched_invoice", {})
        line_items = extracted_data.get("line_items", [])
        first_line = line_items[0] if line_items else {}
        resume = extracted_data.get("bookkeeper_resume", {}) if isinstance(extracted_data, dict) else {}
        if not isinstance(resume, dict):
            resume = {}

        variables = {
            "vendor_name": (
                extracted_data.get("vendor_name")
                or extracted_data.get("contact_name")
                or ""
            ),
            "amount": str(extracted_data.get("amount", "")),
            "currency": extracted_data.get("currency", "GBP"),
            "description": (
                extracted_data.get("description")
                or first_line.get("description")
                or extracted_data.get("reference")
                or ""
            ),
            "transaction_date": (
                extracted_data.get("transaction_date")
                or extracted_data.get("date", "")
            ),
            "category": extracted_data.get("category", ""),
            "notes": extracted_data.get("notes", ""),
            "matched_invoice": "true" if matched_inv else "",
            "invoice_reference": matched_inv.get("invoice_number", ""),
            "account_code": (
                extracted_data.get("account_code")
                or first_line.get("account_code")
                or matched_inv.get("account_code")
                or ""
            ),
            "research_confidence": str(research.get("overall_confidence", "")),
            "xero_email": _XERO_LOGIN_EMAIL,
            "xero_password": _XERO_LOGIN_PASSWORD,
            "has_stored_cookies": extracted_data.get("has_stored_cookies", ""),
            "auth_state": extracted_data.get("auth_state", "unknown"),
            "allow_login": extracted_data.get("allow_login", "true"),
            "resume_last_url": resume.get("last_url", ""),
            "resume_milestone": resume.get("milestone", ""),
            "resume_at": resume.get("updated_at", ""),
            "published_paid_match_ready": (
                "true"
                if (
                    extracted_data.get("bookkeeper_terminal_state") == "published_api_pending_browser_reconciliation"
                    and isinstance(extracted_data.get("accounting_publish"), dict)
                    and str(extracted_data["accounting_publish"].get("status") or "").strip().lower() == "published"
                    and isinstance(extracted_data["accounting_publish"].get("payment"), dict)
                    and str(extracted_data["accounting_publish"]["payment"].get("status") or "").strip().lower() == "paid"
                )
                else ""
            ),
        }
        variables["statement_search_hint"] = _derive_statement_search_hint(variables.get("description") or "")

        if not prompt_content:
            raise RuntimeError(
                f"Missing required prompt '{prompt_key}' in PromptManager for bookkeeper step '{step_name}'."
            )

        logger.debug(f"Rendering prompt for {step_name} with xero_email={_XERO_LOGIN_EMAIL[:5]}... has_stored_cookies={variables.get('has_stored_cookies', 'NOT_SET')}")
        rendered = _render_template(prompt_content, variables)
        return _enforce_prompt_guardrails(step_name, rendered, variables)


def _enforce_prompt_guardrails(step_name: str, rendered_prompt: str, variables: Dict[str, Any]) -> str:
    """Add deterministic credential/login guardrails to bookkeeper prompts.

    This protects execution when DB prompt versions drift and omit critical
    login constraints.
    """
    if step_name not in {"xero_login", "bank_reconciliation", "bank_reconciliation_paid_match"}:
        return rendered_prompt

    xero_email = (variables.get("xero_email") or "").strip()
    xero_password = (variables.get("xero_password") or "").strip()
    has_credentials = bool(xero_email and xero_password)
    has_stored_cookies = bool((variables.get("has_stored_cookies") or "").strip())
    auth_state = (variables.get("auth_state") or "unknown").strip().lower()
    allow_login = str(variables.get("allow_login", "true")).strip().lower() in {"true", "1", "yes"}

    credential_section = (
        f"Email: {xero_email}\nPassword: {xero_password}"
        if has_credentials
        else "No valid credentials were provided."
    )
    cookie_hint = (
        "Stored cookies are available. Try cookie-authenticated navigation first, "
        "then use credentials only if redirected to login."
        if has_stored_cookies
        else "Stored cookies are not available. Credentials are required for login."
    )

    guardrails = f"""

== AUTHENTICATION GUARDRAILS (MANDATORY) ==
- {cookie_hint}
- auth_state={auth_state}; allow_login={str(allow_login).lower()}
- If auth_state=authenticated OR allow_login=false: NEVER navigate to login.xero.com and NEVER attempt credential entry.
- Use ONLY the credentials listed below. Never invent, guess, or substitute credentials.
- Never use placeholder credentials such as demo@xero.com, demo_password, test@example.com, or any synthetic value.
- If login remains blocked after one credential attempt, stop and return failure with reauth_required=true.
- Do not keep retrying login in a loop.

== CREDENTIALS ==
{credential_section}
"""

    deterministic_hint = ""
    if step_name in {"bank_reconciliation", "bank_reconciliation_paid_match"}:
        deterministic_hint = """

== RECONCILIATION COMPLETION CONTRACT (MANDATORY) ==
- Goal: reconcile exactly one target statement line, then stop.
- If the target line already shows reconciled/completed state, return success with `reconciled=true` and reason `already_reconciled`.
- After clicking OK/Reconcile on the target line, do not continue broad exploratory browsing. Stop immediately after the first clear inline confirmation.
- Return structured output fields when available:
  - `reconciled` (boolean)
  - `provider_transaction_id` (string; transaction ID / reference if visible)
  - `verification_method` (one of: "line_disappeared", "ui_reconciled_badge", "reconciled_list", "already_reconciled")
  - `amount_reconciled` and `currency` (if visible)
- Use reconciled-list navigation only as fallback evidence when immediate line-level confirmation is not available.
"""
        if step_name == "bank_reconciliation_paid_match" or str(variables.get("published_paid_match_ready") or "").strip().lower() in {"true", "1", "yes"}:
            search_hint = str(variables.get("statement_search_hint") or "").strip()
            deterministic_hint += """

== API-PUBLISHED PAID BILL HANDOFF (MANDATORY) ==
- This bill has already been created in Xero and marked paid by the API path.
- Treat the green matched payment row as the target record, not as a discovery hint.
- Start queue search with the shortest distinctive merchant token from the statement description, not the full sentence.
- Stay on the Match tab for the target statement line.
- If the exact matched payment row is visible and the OK button is visible, click OK immediately.
- Once OK is clicked, stop the run after the first clear inline confirmation. Do not navigate elsewhere to keep browsing.
- Do NOT type into account code, contact, description, tax, or create-form fields while the green matched payment row is visible.
- Do NOT switch to Create unless no exact paid match row exists for the target statement line.
- Do NOT open or rely on Find & Match for this path unless no exact matched payment row is present.
- Use Find & Match only as fallback when the paid bill match is not already present.
"""
            if search_hint:
                deterministic_hint += f"- Preferred first search query for this line: `{search_hint}`.\n"

    resume_hint = ""
    if step_name in {"bank_reconciliation", "bank_reconciliation_paid_match"}:
        resume_url = (variables.get("resume_last_url") or "").strip()
        resume_milestone = (variables.get("resume_milestone") or "").strip()
        if resume_url or resume_milestone:
            resume_hint = f"""

== RESUME HINT ==
- Previous checkpoint: {resume_milestone or "unknown"}
- Last URL: {resume_url or "unknown"}
- First check if the line is already reconciled before re-reconciling.
"""

    return f"{rendered_prompt.rstrip()}{guardrails}{deterministic_hint}{resume_hint}\n"


def _get_default_prompt(step_name: str) -> str:
    raise RuntimeError(
        f"Default prompt fallback is disabled in strict mode (step: {step_name})."
    )


def _render_template(template: str, variables: Dict[str, Any]) -> str:
    """Render a prompt template with variable substitution.

    Supports:
    - {{variable}} — simple substitution
    - {{#if variable}}...{{/if}} — conditional blocks (included when variable is truthy)
    """
    result = template

    # Handle {{#if var}}...{{else}}...{{/if}} conditional blocks (else is optional)
    def _replace_conditional_else(match):
        var_name = match.group(1)
        if_content = match.group(2)
        else_content = match.group(3) or ""
        return if_content if variables.get(var_name) else else_content

    result = re.sub(
        r"\{\{#if (\w+)\}\}(.*?)(?:\{\{else\}\}(.*?))?\{\{/if\}\}",
        _replace_conditional_else,
        result,
        flags=re.DOTALL,
    )

    # Simple {{variable}} substitution
    for key, value in variables.items():
        placeholder = f"{{{{{key}}}}}"
        result = result.replace(placeholder, str(value) if value is not None else "")
    return result


def get_verification_prompt(*, vendor: str, amount: str, currency: str = "GBP") -> str:
    """
    Return a focused read-only task description for Agent 2 (verification browser agent).

    The agent must navigate to Xero's reconciled transactions list and confirm
    the specific transaction appears. No modifications to Xero data are allowed.
    This prompt is intended as fallback verification when API verification is unavailable.
    """
    return (
        f"Navigate to Xero → Accounting → Bank Accounts → [the bank account] → Reconciled transactions.\n\n"
        f"Find the transaction with:\n"
        f"- Vendor / Contact: {vendor}\n"
        f"- Amount: {currency} {amount}\n\n"
        f"Confirm whether this transaction appears in the reconciled list.\n\n"
        f'Return JSON only: {{"verified": true or false, '
        f'"found_transaction": {{...details if found, null if not found}}}}\n\n'
        f"Do NOT click any buttons that modify data. Read-only verification only."
    )


def clear_cache() -> None:
    """Clear the prompts cache — useful for testing or when prompts change."""
    global _PROMPTS_CACHE, _CACHE_LOADED
    _PROMPTS_CACHE = {}
    _CACHE_LOADED = False
    logger.info("Bookkeeper prompts cache cleared")
