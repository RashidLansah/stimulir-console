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

    # Xero reconciliation UI is easy for models to misinterpret (Create is a tab, not a submit CTA).
    # Append deterministic UI notes so DB prompt versions can't drift into "click Create to submit".
    xero_ui_notes = ""
    if step_name == "bank_reconciliation":
        vendor_name = (variables.get("vendor_name") or "").strip() or "the vendor"
        currency = (variables.get("currency") or "GBP").strip()
        amount = (variables.get("amount") or "").strip()
        transaction_date = (variables.get("transaction_date") or "").strip()
        account_code = (variables.get("account_code") or "").strip()
        category = (variables.get("category") or "").strip()
        xero_ui_notes = f"""

== XERO UI NOTES (READ CAREFULLY) ==
- "Create" is a TAB in the right panel. There is usually NO "Create" submit button.
- After filling the Create form, the action that actually reconciles is the bottom button labeled "OK" or "OK Save" (or "Reconcile" on Match tab).
- The "Add details" link is OPTIONAL (expands extra fields). It is NOT the reconcile/submit action.
- Selecting the statement line should open the right-side panel with tabs (Match/Create/Transfer/Discuss). If you only tick a checkbox and the panel isn't visible, click the statement line itself.

== FIND THE RIGHT LINE (ALLOW SMALL DATE DRIFT) ==
- Prioritize matching {currency} {amount} and {vendor_name}.
- The date can be off by +/- 1 day due to timezone/posting differences (target: {transaction_date}).

== CREATE TAB: HOW TO FILL (NO SILENT FAILS) ==
- Who: type "{vendor_name}" and select the suggested contact (not just free text).
- What: click the account dropdown and SELECT an option.
  - If account code "{account_code}" is not available, select the closest "Software" / "IT Software" / "{category}" expense account.
- Why: "{variables.get("description") or ""}"
- After clicking OK/OK Save, verify success by one of:
  - the statement line disappears/marks reconciled, OR
  - the reconcile item count decreases (e.g., "Reconcile 14 items" -> "Reconcile 13 items").
- If nothing changes, look for validation errors (red-highlight fields / required markers) and fix them before retrying OK.

== IF THE TARGET LINE IS NOT IN THE RECONCILE LIST ==
- It may already be reconciled (for example, manually or by a previous run).
- Click "View all Reconciled" (or open the "Reconciled transactions" list) and use the search box to find the transaction by:
  - Payee: "{vendor_name}"
  - Amount: {currency} {amount}
  - Date: near {transaction_date}
- If you find a reconciled row matching the vendor + amount (and close date), treat the task as SUCCESS and return:
  - "reconciled": true
  - "method": "already_reconciled"
  - Fill "vendor_entered"/"account_code_entered" from what you can read in the reconciled row (account code is often visible there).
  - "amount_reconciled" should be the reconciled amount shown (must match {amount}).
  - Put in "notes" that the line was already reconciled and include whether it looked "Manual" vs "Match/Create" if visible.
"""

    output_contract = """

== OUTPUT CONTRACT (FINAL RESPONSE JSON ONLY) ==
- Your final response MUST be a single JSON object (no markdown, no surrounding text).
- If blocked by auth, return:
{
  "reconciled": false,
  "reauth_required": true,
  "blocked_reason": "login_wall|waf_block|missing_credentials",
  "notes": "short reason"
}
"""

    return f"{rendered_prompt.rstrip()}{guardrails}{xero_ui_notes}{output_contract}\n"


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

        "bank_reconciliation": """Reconcile a bank transaction in Xero for the "Mettle" account.

{{#if has_stored_cookies}}== STORED SESSION COOKIES AVAILABLE ==
You have stored Xero session cookies. You should already be logged in.{{/if}}

== TRANSACTION TO RECONCILE ==
- Vendor/Payee: {{vendor_name}}
- Amount: {{currency}} {{amount}}
- Date: {{transaction_date}}
- Description: {{description}}
- Category: {{category}}
{{#if matched_invoice}}- Matched Invoice: {{invoice_reference}}{{/if}}
{{#if account_code}}- Suggested Account: {{account_code}}{{/if}}

== NAVIGATION ==
{{#if has_stored_cookies}}OPTION A (Direct access with cookies - TRY FIRST):
1. Navigate directly to https://go.xero.com/Bank/BankAccounts.aspx (Bank accounts page)
2. If you see the bank accounts page, proceed to step 3 below
3. If redirected to login, go to Option B

OPTION B (if Option A fails):{{/if}}
1. Navigate to Xero login at https://login.xero.com/ or via the Xero homepage
2. Log in with the provided credentials
3. Navigate to Xero Banking section (look for "Business" menu then "Bank accounts")
4. Find the "Mettle" bank account card
5. Click the "Reconcile X items" button on the Mettle card

== FIND THE TRANSACTION ==
4. You'll see a two-panel view: bank statement lines on LEFT, matching options on RIGHT
5. Find the line matching amount {{currency}} {{amount}} near date {{transaction_date}}
6. If not visible, use get_dom() to see page content or scroll down

== RECONCILE ==
7. Check the "Match" tab first — if Xero found an existing match, select it and click "Reconcile"
8. If no match, click the "Create" tab and fill in:
   - Who: "{{vendor_name}}"
   - What: Select "{{account_code}}" (or search "{{category}}")
   - Why: "{{description}}"
   - Tax Rate: Leave as default
9. IMPORTANT: "Create" is a TAB (not a submit button). After filling the form, click the bottom "OK" / "OK Save" button to reconcile.
10. If you see an "Add details" link, it expands optional fields. It is NOT the reconcile/submit action.
11. Verify success by checking the statement line is marked reconciled/disappears, or the "Reconcile X items" count decreases.

== SPLIT TRANSACTIONS ==
If the amount doesn't match a single item but matches multiple:
- Click "Options" above the statement line, select "Split"
- Allocate portions across account codes

== PARTIAL MATCHES ==
If only a partial match exists:
- Use "Find & Match" tab, search for vendor or amount, select closest match

Return a single JSON object as your final response:
{
  "reconciled": true/false,
  "method": "match|create|split|find_and_match|already_reconciled",
  "vendor_entered": "vendor name typed or selected",
  "account_code_entered": "account code selected",
  "amount_reconciled": "exact amount reconciled",
  "description_entered": "description typed",
  "xero_transaction_url": "current URL",
  "items_remaining": "number in Reconcile X items after, if visible",
  "notes": "Any observations"
}""",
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


def clear_cache() -> None:
    """Clear the prompts cache — useful for testing or when prompts change."""
    global _PROMPTS_CACHE, _CACHE_LOADED
    _PROMPTS_CACHE = {}
    _CACHE_LOADED = False
    logger.info("Bookkeeper prompts cache cleared")
