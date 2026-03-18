"""Bookkeeper prompt management — loads and renders Xero automation prompts.

Follows the same pattern as research_prompts.py:
- Loads prompts from database via PromptManager
- Renders templates with task data variables
"""
import logging
import re
from typing import Any, Dict

from pydantic import BaseModel

from app.services.bookkeeper_constants import (
    BookkeeperTerminalState,
    GENERIC_STATEMENT_TOKENS,
)

logger = logging.getLogger(__name__)

_PROMPTS_CACHE: Dict[str, str] = {}
_CACHE_LOADED = False


def _derive_statement_search_hint(description: str) -> str:
    """Prefer the shortest distinctive merchant token over the full statement line."""
    raw = str(description or "").strip()
    if not raw:
        return ""

    chunks = [chunk.strip() for chunk in re.split(r"[\s/|,:;()_-]+", raw) if chunk.strip()]
    preferred: list[str] = []
    for chunk in chunks:
        normalized = re.sub(r"[^a-z0-9.]+", "", chunk.lower())
        if not normalized or normalized in GENERIC_STATEMENT_TOKENS:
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


# ---------------------------------------------------------------------------
# Prompt context model — single source of truth for template variables
# ---------------------------------------------------------------------------

class BookkeeperPromptContext(BaseModel):
    """All injectable context variables for bookkeeper prompt templates.

    Constructed from task_data — single source of truth for template rendering.
    """

    # Transaction identity
    vendor_name: str = ""
    amount: str = ""
    currency: str = "GBP"
    description: str = ""
    transaction_date: str = ""
    category: str = ""
    notes: str = ""

    # Invoice matching
    matched_invoice: str = ""
    invoice_reference: str = ""
    account_code: str = ""

    # Research
    research_confidence: str = ""

    # Auth state (managed by agent-auth-service; no credentials in prompts)
    has_stored_cookies: str = ""
    auth_state: str = "unknown"

    # Resume state
    resume_last_url: str = ""
    resume_milestone: str = ""
    resume_at: str = ""

    # Paid-match readiness
    published_paid_match_ready: str = ""

    # Bank reconciliation
    bank_account_id: str = ""
    bank_rec_url: str = ""
    bank_account_name: str = ""
    statement_search_hint: str = ""

    @classmethod
    def from_task_data(cls, task_data: Dict[str, Any]) -> "BookkeeperPromptContext":
        """Extract all template variables from task_data.

        Mirrors the extraction logic previously inlined in
        ``get_bookkeeper_prompt_async`` — every edge-case guard
        (None checks, nested ``.get()`` chains) is preserved.
        """
        extracted_data = task_data.get("extracted_data", {})
        if not isinstance(extracted_data, dict):
            extracted_data = {}

        research = extracted_data.get("research_results", {})
        if not isinstance(research, dict):
            research = {}

        matched_inv = extracted_data.get("matched_invoice", {})
        if not isinstance(matched_inv, dict):
            matched_inv = {}

        line_items = extracted_data.get("line_items", [])
        if not isinstance(line_items, list):
            line_items = []
        first_line = line_items[0] if line_items else {}
        if not isinstance(first_line, dict):
            first_line = {}

        resume = extracted_data.get("bookkeeper_resume", {})
        if not isinstance(resume, dict):
            resume = {}

        # --- Transaction identity ---
        vendor_name = (
            extracted_data.get("vendor_name")
            or extracted_data.get("contact_name")
            or ""
        )
        amount = str(extracted_data.get("amount", ""))
        currency = extracted_data.get("currency", "GBP")
        description = (
            extracted_data.get("description")
            or first_line.get("description")
            or extracted_data.get("reference")
            or ""
        )
        transaction_date = (
            extracted_data.get("transaction_date")
            or extracted_data.get("date", "")
        )
        category = extracted_data.get("category", "")
        notes = extracted_data.get("notes", "")

        # --- Invoice matching ---
        matched_invoice_flag = "true" if matched_inv else ""
        invoice_reference = matched_inv.get("invoice_number", "")
        account_code = (
            extracted_data.get("account_code")
            or first_line.get("account_code")
            or matched_inv.get("account_code")
            or ""
        )

        # --- Research ---
        research_confidence = str(research.get("overall_confidence", ""))

        # --- Auth state (cookie/session context only — no credentials) ---
        has_stored_cookies = extracted_data.get("has_stored_cookies", "")
        auth_state = extracted_data.get("auth_state", "unknown")

        # --- Resume ---
        resume_last_url = resume.get("last_url", "")
        resume_milestone = resume.get("milestone", "")
        resume_at = resume.get("updated_at", "")

        # --- Paid-match readiness ---
        terminal_state = extracted_data.get("bookkeeper_terminal_state")
        accounting_publish = extracted_data.get("accounting_publish")

        published_paid_match_ready = (
            "true"
            if (
                terminal_state == BookkeeperTerminalState.PUBLISHED_API_PENDING_BROWSER_RECONCILIATION
                and isinstance(accounting_publish, dict)
                and str(accounting_publish.get("status") or "").strip().lower() == "published"
                and isinstance(accounting_publish.get("payment"), dict)
                and str(accounting_publish["payment"].get("status") or "").strip().lower() == "paid"
            )
            else ""
        )

        # --- Bank reconciliation ---
        publish = accounting_publish if isinstance(accounting_publish, dict) else {}
        payment = publish.get("payment", {}) if isinstance(publish.get("payment"), dict) else {}
        payment_raw = payment.get("raw", {}) if isinstance(payment.get("raw"), dict) else {}
        account_info = payment_raw.get("Account", {}) if isinstance(payment_raw.get("Account"), dict) else {}
        bank_account_id = account_info.get("AccountID") or ""
        bank_rec_url = (
            f"https://go.xero.com/BankRec/BankRec.aspx?accountId={bank_account_id}"
            if bank_account_id
            else ""
        )
        bank_account_name = account_info.get("Name") or ""

        # --- Statement search hint ---
        statement_search_hint = _derive_statement_search_hint(description)

        return cls(
            vendor_name=vendor_name,
            amount=amount,
            currency=currency,
            description=description,
            transaction_date=transaction_date,
            category=category,
            notes=notes,
            matched_invoice=matched_invoice_flag,
            invoice_reference=invoice_reference,
            account_code=account_code,
            research_confidence=research_confidence,
            has_stored_cookies=has_stored_cookies,
            auth_state=auth_state,
            resume_last_url=resume_last_url,
            resume_milestone=resume_milestone,
            resume_at=resume_at,
            published_paid_match_ready=published_paid_match_ready,
            bank_account_id=bank_account_id,
            bank_rec_url=bank_rec_url,
            bank_account_name=bank_account_name,
            statement_search_hint=statement_search_hint,
        )

    def to_template_vars(self) -> Dict[str, str]:
        """Flat dict for template rendering."""
        return {k: str(v) if v is not None else "" for k, v in self.model_dump().items()}


# ---------------------------------------------------------------------------
# Prompt loading
# ---------------------------------------------------------------------------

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

    async with get_async_session() as db:
        if not _CACHE_LOADED:
            await load_prompts_from_db(db)

        prompt_key = f"bookkeeper_{step_name}"
        prompt_content = _PROMPTS_CACHE.get(prompt_key)

        ctx = BookkeeperPromptContext.from_task_data(task_data)
        variables = ctx.to_template_vars()

        if not prompt_content:
            raise RuntimeError(
                f"Missing required prompt '{prompt_key}' in PromptManager for bookkeeper step '{step_name}'."
            )

        logger.debug(f"Rendering prompt for {step_name} with auth_state={ctx.auth_state} has_stored_cookies={ctx.has_stored_cookies or 'NOT_SET'}")
        rendered = _render_template(prompt_content, variables)
        return _enforce_prompt_guardrails(step_name, rendered, variables)


def _enforce_prompt_guardrails(step_name: str, rendered_prompt: str, variables: Dict[str, Any]) -> str:
    """Add deterministic auth/navigation guardrails to bookkeeper prompts.

    Auth is handled by the managed auth service (agent-auth-service) via
    cookie-based sessions.  Credentials are never embedded in prompts.
    """
    if step_name not in {"xero_login", "bank_reconciliation", "bank_reconciliation_paid_match"}:
        return rendered_prompt

    has_stored_cookies = bool((variables.get("has_stored_cookies") or "").strip())
    auth_state = (variables.get("auth_state") or "unknown").strip().lower()

    cookie_hint = (
        "Stored cookies are available. The browser session should already be authenticated."
        if has_stored_cookies
        else "No stored cookies. Auth is managed by the auth service — do not attempt manual login."
    )

    guardrails = f"""

== AUTHENTICATION GUARDRAILS (MANDATORY) ==
- {cookie_hint}
- auth_state={auth_state}
- Auth is managed by the agent-auth-service via cookie-based sessions. NEVER enter credentials into login forms.
- If auth_state=authenticated: NEVER navigate to login.xero.com.
- If redirected to a login page, stop and return failure with reauth_required=true.
- Do not attempt credential entry under any circumstances.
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
            bank_rec_url = str(variables.get("bank_rec_url") or "").strip()
            bank_account_name = str(variables.get("bank_account_name") or "").strip()

            nav_instruction = f"1. Navigate directly to: {bank_rec_url}" if bank_rec_url else "1. Navigate to https://go.xero.com/ → Banking → bank account → Reconcile tab"
            if bank_account_name and not bank_rec_url:
                nav_instruction += f" (bank account: {bank_account_name})"

            deterministic_hint += f"""

== API-PUBLISHED PAID BILL HANDOFF (MANDATORY) ==
- This bill has already been created in Xero and marked paid by the API path.
- Your ONLY job: navigate to bank reconciliation, search for the statement line, click OK, and stop.

STEP-BY-STEP PROCEDURE (follow exactly):
{nav_instruction}
2. Use the search box ("Search for Payee, Amount, Reference, Cheque No., or Analysis Code") to search for the target transaction
   - Use the search hint provided below as the search query
3. The search should filter to show the matching bank statement line on the left and a green matched payment row on the right (under the "Match" tab)
4. The green payment row shows the bill payment that was created by API — it is the correct match
5. Click the blue "OK" button that appears between the bank statement line and the green matched payment row
6. Once OK is clicked, STOP. Do not navigate anywhere else. Do not browse further.

CONSTRAINTS:
- Do NOT type into contact, account code, description, tax, or create-form fields
- Do NOT switch to Create tab — stay on Match tab
- Do NOT open Find & Match unless no matched payment row is visible
- Do NOT click on any other transaction — only the one matching the search
- If the OK button is not visible after searching, the match may not have loaded — wait briefly then check again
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
        f'"Return JSON only: {{"verified": true or false, '
        f'"found_transaction": {{...details if found, null if not found}}}}\n\n'
        f"Do NOT click any buttons that modify data. Read-only verification only."
    )


def clear_cache() -> None:
    """Clear the prompts cache — useful for testing or when prompts change."""
    global _PROMPTS_CACHE, _CACHE_LOADED
    _PROMPTS_CACHE = {}
    _CACHE_LOADED = False
    logger.info("Bookkeeper prompts cache cleared")
