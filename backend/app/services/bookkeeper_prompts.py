"""Bookkeeper prompt management — loads and renders Xero automation prompts.

Follows the same pattern as research_prompts.py:
- Loads prompts from database via PromptManager
- Falls back to default prompts if not in DB
- Renders templates with task data variables
"""
import logging
import re
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

_PROMPTS_CACHE: Dict[str, str] = {}
_CACHE_LOADED = False

# Cache Xero credentials at module load time
_XERO_CREDENTIALS_CACHED = False
_XERO_LOGIN_EMAIL: str = ""
_XERO_LOGIN_PASSWORD: str = ""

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


async def load_prompts_from_db(db) -> Dict[str, str]:
    """Load bookkeeper prompts from database via PromptManager."""
    global _PROMPTS_CACHE, _CACHE_LOADED

    try:
        from app.services.prompt_manager import PromptManager

        manager = PromptManager(db)
        # Get prompts with bookkeeper type (or fall back to task type)
        prompts = await manager.get_all_prompts(active_only=True)
        # Filter for bookkeeper prompts
        bookkeeper_prompts = [p for p in prompts if p.key.startswith("bookkeeper_")]
        _PROMPTS_CACHE = {p.key: p.content for p in bookkeeper_prompts}
        _CACHE_LOADED = True
        logger.info(f"Loaded {len(_PROMPTS_CACHE)} bookkeeper prompts from DB")
        return _PROMPTS_CACHE
    except Exception as e:
        logger.warning(f"Failed to load prompts from DB: {e}")
        _PROMPTS_CACHE = {}
        _CACHE_LOADED = True
        return {}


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

        if not prompt_content:
            prompt_content = _get_default_prompt(step_name)
            logger.debug(f"Using default prompt for {step_name}")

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
        }

        logger.debug(f"Rendering prompt for {step_name} with xero_email={_XERO_LOGIN_EMAIL[:5]}... has_stored_cookies={variables.get('has_stored_cookies', 'NOT_SET')}")

        rendered = _render_template(prompt_content, variables)
        return _enforce_prompt_guardrails(step_name, rendered, variables)


def _enforce_prompt_guardrails(step_name: str, rendered_prompt: str, variables: Dict[str, Any]) -> str:
    """Add deterministic credential/login guardrails to bookkeeper prompts.

    This protects execution when DB prompt versions drift and omit critical
    login constraints.
    """
    if step_name not in {"xero_login", "bank_reconciliation"}:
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

    resume_hint = ""
    if step_name == "bank_reconciliation":
        resume_url = (variables.get("resume_last_url") or "").strip()
        resume_milestone = (variables.get("resume_milestone") or "").strip()
        if resume_url or resume_milestone:
            resume_hint = f"""

== RESUME HINT ==
- Previous checkpoint: {resume_milestone or "unknown"}
- Last URL: {resume_url or "unknown"}
- First check if the line is already reconciled before re-reconciling.
"""

    return f"{rendered_prompt.rstrip()}{guardrails}{resume_hint}\n"


def _get_default_prompt(step_name: str) -> str:
    """Get default prompt for step when not found in database.

    These are minimal fallbacks — production prompts should be in DB.
    """
    prompts = {
        "xero_login": """Navigate to Xero and log in using the provided credentials.

{{#if has_stored_cookies}}== STORED SESSION COOKIES AVAILABLE ==
You have stored Xero session cookies. Try accessing Xero directly first.{{/if}}

== CREDENTIALS (use these to log in) ==
Email: {{xero_email}}
Password: {{xero_password}}

Steps:
{{#if has_stored_cookies}}OPTION A (with stored cookies - TRY THIS FIRST):
1. Navigate directly to https://go.xero.com/ (this should use your stored cookies)
2. Check the current URL - if you see app.xero.com or go.xero.com dashboard, you're logged in → call done with logged_in: true, login_method: "stored_cookies"
3. If redirected to login page, proceed to Option B

OPTION B (if Option A fails):{{/if}}
1. Go to https://login.xero.com/
2. Check the current URL - if redirected to Dashboard or app.xero.com, you're already logged in → call done with logged_in: true
3. If you see "Use password instead" link, click it first
4. After clicking "Use password instead", WAIT for password field to appear
5. FILL IN the Email address field with: {{xero_email}} (do NOT use any other email)
6. FILL IN the Password field with: {{xero_password}} (use the exact password provided)
7. Click the "Log in" button
8. Wait for page redirect (URL changes to app.xero.com or Xero Dashboard)
9. If prompted for 2FA/MFA, wait up to 30 seconds for auto-completion
10. If prompted to select an organization, select the first one
11. Use get_url() to confirm you're on the Xero Dashboard

CRITICAL: You MUST use the exact credentials provided above. The email is {{xero_email}} and password is {{xero_password}}.

CRITICAL: After clicking "Use password instead", do NOT navigate away until you have:
- Filled in the password field
- Clicked the Log in button
- Seen the page redirect to app.xero.com or xero.com/dashboard

Return a single JSON object as your final response:
{
  "logged_in": true,
  "organization": "Organization Name",
  "current_url": "https://...",
  "login_method": "credentials|already_logged_in",
  "notes": "Any observations"
}""",

        "bank_reconciliation": """Reconcile a bank transaction in Xero.

== TARGET TRANSACTION ==
Vendor: {{vendor_name}}
Amount: {{currency}} {{amount}}
Date: {{transaction_date}} (allow +/-1 day drift)
Description: {{description}}
{{#if account_code}}Suggested Account Code: {{account_code}} (best-effort; chart-of-accounts varies){{/if}}
{{#if category}}Category: {{category}}{{/if}}
{{#if matched_invoice}}Possible Matching Invoice Reference: {{invoice_reference}} (prefer Match tab if found){{/if}}

== STEPS (follow in order, stop if stuck after 3 retries on any step) ==

1. Navigate to https://go.xero.com/ — you have stored session cookies.
   If redirected to login, STOP and return {"reconciled": false, "reauth_required": true, "blocked_reason": "login_wall"}.

2. Go to Business > Bank accounts. Find the "Mettle" account card and click "Reconcile N items".

3. On the reconciliation page you see bank statement lines on the LEFT.
   Find the line matching {{currency}} {{amount}} from {{vendor_name}} near {{transaction_date}}.
   If not visible, scroll down or use the search/filter. Use get_dom() to inspect page content.

4. Click the statement line row itself (not just the checkbox) to open the right-side panel with tabs: Match / Create / Transfer / Discuss.

5. CHECK MATCH TAB FIRST: If Xero found an existing invoice/bill match, tick it and click "Reconcile" at the bottom. Skip to step 8.

6. If no match, click the "Create" TAB (it is a tab selector, NOT a submit button) and fill:
   - Who: type "{{vendor_name}}" and select from dropdown suggestions
   - What: click the account dropdown and choose the correct account for this expense.
     {{#if account_code}}Try selecting the suggested code "{{account_code}}" if it exists in this Xero org.{{/if}}
     {{#if category}}If the suggested code is missing or incorrect, search for a reasonable account by name (e.g. "{{category}}") and pick the best match.{{/if}}
   - Why: type "{{description}}"
   - Tax: leave default

7. Click the "OK" button at the bottom of the panel. This is the actual reconcile/submit action.
   "Add details" is NOT the submit — it just expands optional fields. Ignore it.

8. VERIFY: confirm success by checking ONE of:
   - The statement line disappears from the list
   - The "Reconcile N items" counter decreased
   - A success banner appears
   If validation errors appear (red highlights), fix them and click OK again.

9. IF THE LINE IS MISSING from the reconcile list, it may already be reconciled.
   Click "View all Reconciled" and search for {{vendor_name}} + {{currency}} {{amount}}.
   If found, return success with method "already_reconciled".

Return ONLY a JSON object (no markdown, no extra text):
{
  "reconciled": true,
  "method": "match|create|already_reconciled",
  "vendor_entered": "vendor name or null if match method",
  "account_code_entered": "account code you selected (or null if match method)",
  "amount_reconciled": "MUST be numeric-only with 2 decimals as a string (example: \"18.56\"). Do NOT include currency codes/symbols/words/parentheses. If unsure, use \"{{amount}}\".",
  "description_entered": "description or null",
  "xero_transaction_url": "current page URL",
  "items_remaining": "MUST be digits-only as a string (example: \"12\") or null. If you cannot read it reliably, return null.",
  "notes": "brief observation"
}

CRITICAL OUTPUT RULES:
- Output MUST be valid JSON (double quotes, no trailing commas).
- Output MUST contain all keys shown.
- Never guess numbers. If you cannot extract a value reliably, use null.
""",
    }

    return prompts.get(step_name, f"Complete the bookkeeping step: {step_name}")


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
