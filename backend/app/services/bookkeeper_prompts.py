"""Bookkeeper prompt management — loads and renders Xero automation prompts.

Follows the same pattern as research_prompts.py:
- Loads prompts from database via PromptManager
- Falls back to default prompts if not in DB
- Renders templates with task data variables
"""
import logging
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
        extracted_data = task_data.get("extracted_data", {})
        variables = {
            "vendor_name": extracted_data.get("vendor_name", ""),
            "amount": str(extracted_data.get("amount", "")),
            "currency": extracted_data.get("currency", "GBP"),
            "description": extracted_data.get("description", ""),
            "transaction_date": extracted_data.get("transaction_date", ""),
            "category": extracted_data.get("category", ""),
            "notes": extracted_data.get("notes", ""),
        }
        
        # Render template with variables
        return _render_template(prompt_content, variables)


def _get_default_prompt(step_name: str) -> str:
    """Get default prompt for step when not found in database.
    
    These are minimal fallbacks — production prompts should be in DB.
    """
    prompts = {
        "xero_login": """Navigate to Xero (https://xero.com) and ensure you are logged in.

Steps:
1. Go to xero.com
2. Check if already logged in (look for Dashboard/Organization selector)
3. If not logged in, use the browser context credentials
4. Complete any 2FA if prompted
5. Confirm you see the Xero Dashboard

Return JSON only:
{
  "logged_in": true/false,
  "organization": "Organization Name"
}""",
        
        "bank_reconciliation": """Perform bank reconciliation in Xero for this transaction:

Transaction Details:
- Vendor: {{vendor_name}}
- Amount: {{currency}} {{amount}}
- Description: {{description}}
- Date: {{transaction_date}}

Steps:
1. Navigate to Accounting → Bank accounts → Bank Reconciliation
2. Look for unreconciled items matching amount {{amount}}
3. Search for vendor "{{vendor_name}}" in the reconciliation list
4. Match the transaction with appropriate account code
5. If no match found, create a new reconciliation entry
6. Save the reconciliation

Return JSON only:
{
  "matched": true/false,
  "transaction_id": "txn_id_or_empty",
  "account_code": "account_code_or_empty",
  "notes": "Any notes about the reconciliation"
}""",
    }
    
    return prompts.get(step_name, f"Complete the bookkeeping step: {step_name}")


def _render_template(template: str, variables: Dict[str, Any]) -> str:
    """Render a prompt template with variable substitution.
    
    Uses simple {{variable}} substitution.
    """
    result = template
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
