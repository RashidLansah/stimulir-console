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

# In-memory cache for prompts
_PROMPTS_CACHE: Dict[str, str] = {}
_CACHE_LOADED = False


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
    from app.core.config import settings

    async with get_async_session() as db:
        if not _CACHE_LOADED:
            await load_prompts_from_db(db)

        # Try to get from cache first
        prompt_key = f"bookkeeper_{step_name}"
        prompt_content = _PROMPTS_CACHE.get(prompt_key)

        if not prompt_content:
            # Fallback to default prompts
            prompt_content = _get_default_prompt(step_name)
            logger.debug(f"Using default prompt for {step_name}")

        # Prepare variables for template rendering
        # Uses fallback chains to handle both standardized and Xero-native field names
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
            # Research-derived fields
            "matched_invoice": "true" if matched_inv else "",
            "invoice_reference": matched_inv.get("invoice_number", ""),
            "account_code": (
                extracted_data.get("account_code")
                or first_line.get("account_code")
                or matched_inv.get("account_code")
                or ""
            ),
            "research_confidence": str(research.get("overall_confidence", "")),
            # Xero login credentials (from env vars)
            "xero_email": settings.XERO_LOGIN_EMAIL or "",
            "xero_password": settings.XERO_LOGIN_PASSWORD or "",
        }

        # Render template with variables
        return _render_template(prompt_content, variables)


def _get_default_prompt(step_name: str) -> str:
    """Get default prompt for step when not found in database.

    These are minimal fallbacks — production prompts should be in DB.
    """
    prompts = {
        "xero_login": """Navigate to Xero and log in if needed.

Steps:
1. Go to https://login.xero.com/
2. If you are redirected to the Dashboard or an organization page, you are already logged in — skip to step 6
3. If you see a login form (Email address + Password fields):
   {{#if xero_email}}- Click the Email address field and type "{{xero_email}}"
    - Click the Password field and type "{{xero_password}}"
    - Click the Log in button (the blue button below the password field)
    - Wait up to 10 seconds for the page to redirect{{else}}- No credentials available — call done with logged_in: false and notes explaining that credentials are required{{/if}}
4. If prompted for 2FA/MFA, wait up to 30 seconds for auto-completion
5. If prompted to select an organization, select the first one available
6. Confirm you can see the Xero Dashboard or organization selector

Return JSON only by calling the done action with this exact structure:
ACTION: {"done": {"text": "{\"logged_in\": true, \"organization\": \"Organization Name\", \"current_url\": \"https://...\", \"login_method\": \"cookies|credentials|already_logged_in\", \"notes\": \"Any relevant observations\"}"}}

IMPORTANT: You MUST use the done action to complete this task. Do not just output JSON text.""",

        "bank_reconciliation": """Reconcile a bank transaction in Xero for the "Mettle" account.

== TRANSACTION TO RECONCILE ==
- Vendor/Payee: {{vendor_name}}
- Amount: {{currency}} {{amount}}
- Date: {{transaction_date}}
- Description: {{description}}
- Category: {{category}}
{{#if matched_invoice}}- Matched Invoice: {{invoice_reference}}{{/if}}
{{#if account_code}}- Suggested Account: {{account_code}}{{/if}}

== NAVIGATION ==
1. Click "Business" in the top menu, then "Bank accounts"
2. Find the "Mettle" bank account card
3. Click the blue "Reconcile X items" button on the Mettle card

== FIND THE TRANSACTION ==
4. Two-panel view: bank statement lines LEFT, matching options RIGHT
5. Find the line matching amount {{currency}} {{amount}} near date {{transaction_date}}
6. If not visible, scroll down or use date navigation

== RECONCILE ==
7. Check the "Match" tab first — if Xero found an existing match, select it and click "Reconcile"
8. If no match, click "Create" tab and fill in:
   - Who: "{{vendor_name}}"
   - What: Select "{{account_code}}" (or search "{{category}}")
   - Why: "{{description}}"
   - Tax Rate: Leave as default
9. Click "OK" to reconcile

== SPLIT TRANSACTIONS ==
If the amount does not match a single item but matches multiple smaller items:
- Click "Options" above the statement line, select "Split"
- Allocate portions across account codes

== PARTIAL MATCHES ==
If only a partial match exists:
- Use "Find & Match" tab, search for vendor or amount, select closest match

Return JSON only:
{
  "reconciled": true/false,
  "method": "match|create|split|find_and_match",
  "vendor_entered": "vendor name typed or selected",
  "account_code_entered": "account code selected",
  "amount_reconciled": "exact amount reconciled",
  "description_entered": "description typed",
  "xero_transaction_url": "URL if visible",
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
