"""
Research Prompts Service - XML-tagged templates for safe browser-use research.

Key principles:
- NEVER concatenate user data directly into prompts
- Use XML tags to clearly delimit data sections
- Escape special characters in user input
- Agent instructions are separate from data

This prevents prompt injection attacks when researching bank transactions.

Prompts are loaded from the database via PromptManager.
Edit prompts in Overlord UI or update YAML and click Sync.
"""
import html
import json as json_module
import logging
import re
from typing import List, Dict, Any, Optional, TYPE_CHECKING
from datetime import datetime, timedelta
from dataclasses import dataclass

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

# In-memory cache for prompts loaded from database
_DB_PROMPTS_CACHE: Dict[str, str] = {}
_DB_CACHE_LOADED = False


async def load_prompts_from_db(db: "AsyncSession") -> Dict[str, str]:
    """
    Load prompts from database via PromptManager.
    Returns a dict mapping prompt key -> content.
    """
    global _DB_PROMPTS_CACHE, _DB_CACHE_LOADED

    try:
        from app.services.prompt_manager import PromptManager

        manager = PromptManager(db)
        all_prompts = await manager.get_all_prompts(active_only=True)

        _DB_PROMPTS_CACHE = {p.key: p.content for p in all_prompts}
        _DB_CACHE_LOADED = True

        logger.info(f"Loaded {len(_DB_PROMPTS_CACHE)} prompts from database")
        return _DB_PROMPTS_CACHE

    except Exception as e:
        logger.error(f"Error loading prompts from database: {e}")
        return {}


async def get_prompt_content_async(db: "AsyncSession", key: str) -> Optional[str]:
    """
    Get prompt content by key from database.

    Args:
        db: Async database session
        key: Prompt key (e.g., 'gmail_invoice_search')

    Returns:
        Prompt content string or None if not found
    """
    global _DB_PROMPTS_CACHE, _DB_CACHE_LOADED

    # Try database first
    if not _DB_CACHE_LOADED:
        await load_prompts_from_db(db)

    return _DB_PROMPTS_CACHE.get(key)


def get_prompt_content(key: str) -> Optional[str]:
    """
    Synchronous access to in-memory DB prompt cache only.

    Strict mode: this does not attempt any filesystem/YAML fallback.
    """
    if not _DB_CACHE_LOADED:
        raise RuntimeError(
            "Research prompt cache not loaded. Call load_prompts_from_db() "
            "or use get_prompt_content_async() with a DB session."
        )
    return _DB_PROMPTS_CACHE.get(key)


def reload_prompts():
    """Clear prompt caches to force reload on next access."""
    global _DB_PROMPTS_CACHE, _DB_CACHE_LOADED
    _DB_PROMPTS_CACHE = {}
    _DB_CACHE_LOADED = False
    logger.info("Prompt caches cleared")


@dataclass
class ResearchPrompt:
    """A research prompt with metadata."""
    name: str
    description: str
    prompt: str
    required_domains: List[str]  # Domains needed for this research
    priority: int = 0  # Higher = run first


def escape_xml(value: Any) -> str:
    """Escape special characters for safe XML embedding."""
    if value is None:
        return ""
    return html.escape(str(value))


def _render_prompt_template(template: str, variables: Dict[str, Any]) -> str:
    """
    Render a prompt template with variable substitution.

    Supports {{variable_name}} syntax from YAML files.
    Preserves literal braces in JSON examples.

    Args:
        template: The prompt template string
        variables: Dictionary of variable values

    Returns:
        Rendered prompt string
    """
    result = template
    for var_name, value in variables.items():
        placeholder = f"{{{{{var_name}}}}}"  # {{variable_name}}
        result = result.replace(placeholder, str(value))
    return result


def _enforce_research_prompt_guardrails(step_name: str, rendered_prompt: str) -> str:
    """Append deterministic auth-wall handling guardrails for Google research steps.

    Research runs against Gmail/Calendar in session-only mode and must never let the
    browser agent attempt credential entry. This guardrail layer prevents prompt
    drift in PromptManager from re-introducing login attempts.
    """
    guarded_steps = {"gmail_invoice_search", "gmail_context_search", "calendar_event_search"}
    if step_name not in guarded_steps:
        return rendered_prompt

    marker = "AUTHENTICATION GUARDRAILS (MANDATORY)"
    if marker in rendered_prompt:
        return rendered_prompt

    guardrails = (
        "<auth_guardrails>\n"
        "AUTHENTICATION GUARDRAILS (MANDATORY):\n"
        "- This is a session-only Google Gmail/Calendar run.\n"
        "- NEVER attempt to sign in, choose account, type email/password, type MFA/OTP, or submit auth forms.\n"
        "- NEVER ask the user for credentials inside agent output.\n"
        "- If any auth wall/challenge appears (accounts.google.com, account chooser, verify it's you, 2FA), stop immediately.\n"
        "- Return auth handoff fields in the outer JSON contract:\n"
        '  "needs_reauth": true\n'
        '  "blocked_reason": "login_wall"\n'
        '  "reason": "auth_wall_detected"\n'
        "</auth_guardrails>"
    )

    return f"{rendered_prompt.rstrip()}\n\n{guardrails}\n"


def format_date_range(transaction_date: str, days_before: int = 14, days_after: int = 3) -> tuple:
    """Calculate date range for searching around a transaction date."""
    try:
        date = datetime.fromisoformat(transaction_date.replace('Z', '+00:00'))
    except (ValueError, AttributeError):
        date = datetime.utcnow()

    start = (date - timedelta(days=days_before)).strftime('%Y-%m-%d')
    end = (date + timedelta(days=days_after)).strftime('%Y-%m-%d')
    return start, end


# =============================================================================
# PROMPT LOADING FROM DATABASE
# =============================================================================
# Prompts are loaded from database via PromptManager.
# Edit in Overlord UI or update YAML and click Sync.

async def _get_gmail_invoice_search_async(db: "AsyncSession") -> str:
    """Get Gmail invoice search prompt from database."""
    content = await get_prompt_content_async(db, 'gmail_invoice_search')
    if content:
        return content
    raise RuntimeError("Missing required prompt 'gmail_invoice_search' in PromptManager")


async def _get_gmail_context_search_async(db: "AsyncSession") -> str:
    """Get Gmail context search prompt from database."""
    content = await get_prompt_content_async(db, 'gmail_context_search')
    if content:
        return content
    raise RuntimeError("Missing required prompt 'gmail_context_search' in PromptManager")


async def _get_calendar_event_search_async(db: "AsyncSession") -> str:
    """Get Calendar event search prompt from database."""
    content = await get_prompt_content_async(db, 'calendar_event_search')
    if content:
        return content
    raise RuntimeError("Missing required prompt 'calendar_event_search' in PromptManager")


# Synchronous cached accessors (cache must be preloaded from DB)
def _get_gmail_invoice_search() -> str:
    """Get Gmail invoice search prompt (sync, no fallback)."""
    content = get_prompt_content('gmail_invoice_search')
    if content:
        return content
    raise RuntimeError("Missing required prompt 'gmail_invoice_search' in PromptManager cache")


def _get_gmail_context_search() -> str:
    """Get Gmail context search prompt (sync, no fallback)."""
    content = get_prompt_content('gmail_context_search')
    if content:
        return content
    raise RuntimeError("Missing required prompt 'gmail_context_search' in PromptManager cache")


def _get_calendar_event_search() -> str:
    """Get Calendar event search prompt (sync, no fallback)."""
    content = get_prompt_content('calendar_event_search')
    if content:
        return content
    raise RuntimeError("Missing required prompt 'calendar_event_search' in PromptManager cache")


# =============================================================================
# PROMPT GENERATION
# =============================================================================

async def get_research_prompts_async(
    db: "AsyncSession",
    task_data: Dict[str, Any]
) -> List[ResearchPrompt]:
    """
    Generate research prompts based on task data (async version).

    Loads prompts from database via PromptManager.

    Args:
        db: Async database session
        task_data: Dictionary containing transaction data

    Returns:
        List of ResearchPrompt objects to execute
    """
    prompts = []

    # Extract and escape data
    vendor_name = escape_xml(
        task_data.get('vendor_name') or
        task_data.get('contact_name') or
        task_data.get('vendor') or
        'Unknown'
    )
    amount = escape_xml(task_data.get('amount', '0.00'))
    currency = escape_xml(task_data.get('currency', 'GBP'))
    transaction_date = task_data.get('transaction_date', task_data.get('date', ''))
    reference = escape_xml(task_data.get('reference', ''))
    description = escape_xml(task_data.get('description', ''))
    category = escape_xml(task_data.get('category', 'General'))

    # Calculate date range
    date_range_start, date_range_end = format_date_range(transaction_date)

    # Extract day of month
    transaction_day = ''
    if transaction_date:
        try:
            date_str = str(transaction_date).split('T')[0]
            parts = date_str.split('-')
            if len(parts) >= 3:
                transaction_day = parts[2].lstrip('0')
        except Exception:
            pass

    # Format common substitutions
    substitutions = {
        'vendor_name': vendor_name,
        'amount': amount,
        'currency': currency,
        'transaction_date': escape_xml(transaction_date),
        'transaction_day': transaction_day,
        'reference': reference,
        'description': description,
        'category': category,
        'date_range_start': date_range_start,
        'date_range_end': date_range_end,
    }

    # 1. Always search Gmail for invoices
    gmail_invoice_prompt = await _get_gmail_invoice_search_async(db)
    gmail_invoice_prompt = _render_prompt_template(gmail_invoice_prompt, substitutions)
    gmail_invoice_prompt = _enforce_research_prompt_guardrails("gmail_invoice_search", gmail_invoice_prompt)
    prompts.append(ResearchPrompt(
        name="gmail_invoice_search",
        description=f"Search Gmail for invoice/receipt from {vendor_name}",
        prompt=gmail_invoice_prompt,
        required_domains=[".google.com", "mail.google.com"],
        priority=10,
    ))

    # 2. For amounts > 100, also search for context
    try:
        amount_float = float(str(amount).replace(',', ''))
        if amount_float > 100:
            gmail_context_prompt = await _get_gmail_context_search_async(db)
            gmail_context_prompt = _render_prompt_template(gmail_context_prompt, substitutions)
            gmail_context_prompt = _enforce_research_prompt_guardrails("gmail_context_search", gmail_context_prompt)
            prompts.append(ResearchPrompt(
                name="gmail_context_search",
                description=f"Search Gmail for context about {vendor_name} expense",
                prompt=gmail_context_prompt,
                required_domains=[".google.com", "mail.google.com"],
                priority=5,
            ))
    except (ValueError, TypeError):
        pass

    # 3. For travel category, search calendar
    travel_categories = ['travel', 'flight', 'hotel', 'accommodation', 'transport', 'conference']
    if any(cat in category.lower() for cat in travel_categories):
        calendar_prompt = await _get_calendar_event_search_async(db)
        calendar_prompt = _render_prompt_template(calendar_prompt, substitutions)
        calendar_prompt = _enforce_research_prompt_guardrails("calendar_event_search", calendar_prompt)
        prompts.append(ResearchPrompt(
            name="calendar_event_search",
            description=f"Search Calendar for events related to {vendor_name}",
            prompt=calendar_prompt,
            required_domains=[".google.com", "calendar.google.com"],
            priority=3,
        ))

    # Sort by priority (highest first)
    prompts.sort(key=lambda p: p.priority, reverse=True)

    return prompts


def get_research_prompts(task_data: Dict[str, Any]) -> List[ResearchPrompt]:
    """
    Generate research prompts based on task data.

    Args:
        task_data: Dictionary containing:
            - vendor_name: Vendor/merchant name
            - amount: Transaction amount
            - currency: Currency code (default: GBP)
            - transaction_date: Date of transaction
            - reference: Bank reference
            - description: Transaction description
            - category: Expense category

    Returns:
        List of ResearchPrompt objects to execute
    """
    prompts = []

    # Extract and escape data
    # Check multiple possible field names for vendor (Xero uses contact_name)
    vendor_name = escape_xml(
        task_data.get('vendor_name') or
        task_data.get('contact_name') or
        task_data.get('vendor') or
        'Unknown'
    )
    amount = escape_xml(task_data.get('amount', '0.00'))
    currency = escape_xml(task_data.get('currency', 'GBP'))
    transaction_date = task_data.get('transaction_date', task_data.get('date', ''))
    reference = escape_xml(task_data.get('reference', ''))
    description = escape_xml(task_data.get('description', ''))
    category = escape_xml(task_data.get('category', 'General'))

    # Calculate date range
    date_range_start, date_range_end = format_date_range(transaction_date)

    # Extract day of month for optimized search (e.g., "28" from "2025-12-28")
    transaction_day = ''
    if transaction_date:
        try:
            # Handle various date formats: "2025-12-28", "2025-12-28T10:00:00", etc.
            date_str = str(transaction_date).split('T')[0]  # Remove time if present
            parts = date_str.split('-')
            if len(parts) >= 3:
                transaction_day = parts[2].lstrip('0')  # "28" not "028"
        except Exception:
            pass

    # Format common substitutions
    substitutions = {
        'vendor_name': vendor_name,
        'amount': amount,
        'currency': currency,
        'transaction_date': escape_xml(transaction_date),
        'transaction_day': transaction_day,
        'reference': reference,
        'description': description,
        'category': category,
        'date_range_start': date_range_start,
        'date_range_end': date_range_end,
    }

    # 1. Always search Gmail for invoices
    gmail_invoice_prompt = _get_gmail_invoice_search()
    gmail_invoice_prompt = _render_prompt_template(gmail_invoice_prompt, substitutions)
    gmail_invoice_prompt = _enforce_research_prompt_guardrails("gmail_invoice_search", gmail_invoice_prompt)
    prompts.append(ResearchPrompt(
        name="gmail_invoice_search",
        description=f"Search Gmail for invoice/receipt from {vendor_name}",
        prompt=gmail_invoice_prompt,
        required_domains=[".google.com", "mail.google.com"],
        priority=10,
    ))

    # 2. For amounts > 100, also search for context
    try:
        amount_float = float(str(amount).replace(',', ''))
        if amount_float > 100:
            gmail_context_prompt = _get_gmail_context_search()
            gmail_context_prompt = _render_prompt_template(gmail_context_prompt, substitutions)
            gmail_context_prompt = _enforce_research_prompt_guardrails("gmail_context_search", gmail_context_prompt)
            prompts.append(ResearchPrompt(
                name="gmail_context_search",
                description=f"Search Gmail for context about {vendor_name} expense",
                prompt=gmail_context_prompt,
                required_domains=[".google.com", "mail.google.com"],
                priority=5,
            ))
    except (ValueError, TypeError):
        pass

    # 3. For travel category, search calendar
    travel_categories = ['travel', 'flight', 'hotel', 'accommodation', 'transport', 'conference']
    if any(cat in category.lower() for cat in travel_categories):
        calendar_prompt = _get_calendar_event_search()
        calendar_prompt = _render_prompt_template(calendar_prompt, substitutions)
        calendar_prompt = _enforce_research_prompt_guardrails("calendar_event_search", calendar_prompt)
        prompts.append(ResearchPrompt(
            name="calendar_event_search",
            description=f"Search Calendar for events related to {vendor_name}",
            prompt=calendar_prompt,
            required_domains=[".google.com", "calendar.google.com"],
            priority=3,
        ))

    # Sort by priority (highest first)
    prompts.sort(key=lambda p: p.priority, reverse=True)

    return prompts


def get_all_required_domains(prompts: List[ResearchPrompt]) -> List[str]:
    """Get unique list of all domains required by the prompts."""
    domains = set()
    for prompt in prompts:
        domains.update(prompt.required_domains)
    return list(domains)


def _sanitize_json_string(json_str: str) -> str:
    """
    Fix common LLM JSON mistakes:
    - Trailing commas: {"key": "value",} -> {"key": "value"}
    - Single quotes: {'key': 'value'} -> {"key": "value"}
    - Unquoted keys: {key: "value"} -> {"key": "value"}
    - Python literals: True/False/None -> true/false/null
    """
    import re

    s = json_str

    # Fix trailing commas before } or ]
    s = re.sub(r',(\s*[}\]])', r'\1', s)

    # Fix Python boolean/None literals (outside of strings)
    # This is a simple approach - replace whole words
    s = re.sub(r'\bTrue\b', 'true', s)
    s = re.sub(r'\bFalse\b', 'false', s)
    s = re.sub(r'\bNone\b', 'null', s)

    return s


def _parse_prose_research_output(text: str) -> dict | None:
    """
    Parse prose/markdown research output when JSON parsing fails.
    Extracts structured data from patterns like:
    - "✅ **Invoice Found**: Yes"
    - "**Confidence**: 0.95"
    """
    import re

    result = {}

    # Check for invoice found indicators
    invoice_patterns = [
        r'invoice\s*found[:\s]*yes',
        r'✅.*invoice\s*found',
        r'found.*invoice.*yes',
        r'"found_invoice":\s*true',
    ]
    for pattern in invoice_patterns:
        if re.search(pattern, text, re.IGNORECASE):
            result['found_invoice'] = True
            break
    else:
        no_invoice_patterns = [
            r'invoice\s*found[:\s]*no',
            r'no\s*invoice\s*found',
            r'"found_invoice":\s*false',
        ]
        for pattern in no_invoice_patterns:
            if re.search(pattern, text, re.IGNORECASE):
                result['found_invoice'] = False
                break

    # Extract confidence value
    confidence_patterns = [
        r'\*\*confidence\*\*[:\s]*([0-9.]+)',
        r'confidence[:\s]*([0-9.]+)',
        r'"confidence"[:\s]*([0-9.]+)',
    ]
    for pattern in confidence_patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            try:
                conf = float(match.group(1))
                if 0 <= conf <= 1:
                    result['confidence'] = conf
                elif 0 <= conf <= 100:
                    result['confidence'] = conf / 100
                break
            except ValueError:
                pass

    # Extract invoice details
    invoice_details = {}
    email_subject_match = re.search(r'email\s*subject[:\s]*["\']?([^"\'\n]+)', text, re.IGNORECASE)
    if email_subject_match:
        invoice_details['email_subject'] = email_subject_match.group(1).strip()
    email_from_match = re.search(r'email\s*from[:\s]*["\']?([^"\'\n]+)', text, re.IGNORECASE)
    if email_from_match:
        invoice_details['email_from'] = email_from_match.group(1).strip()
    invoice_num_match = re.search(r'invoice\s*(?:number|#|no)[:\s]*["\']?([A-Z0-9-]+)', text, re.IGNORECASE)
    if invoice_num_match:
        invoice_details['invoice_number'] = invoice_num_match.group(1).strip()

    if invoice_details:
        result['invoice_details'] = invoice_details

    # Only return if we extracted something meaningful
    if result.get('found_invoice') is not None or result.get('confidence') is not None:
        return result
    return None


def _robust_parse(value: str, *, allow_text_extract: bool = True) -> Any:
    """
    Robustly parse a string as JSON/dict using multiple strategies.
    Returns parsed dict/list or None if all strategies fail.
    """
    import ast

    if not value or not value.strip():
        return None

    s = value.strip()

    # Strategy 1: Direct JSON parse
    try:
        return json_module.loads(s)
    except (json_module.JSONDecodeError, ValueError):
        pass

    # Strategy 2: Sanitize and parse JSON
    try:
        sanitized = _sanitize_json_string(s)
        return json_module.loads(sanitized)
    except (json_module.JSONDecodeError, ValueError):
        pass

    # Strategy 3: ast.literal_eval (handles Python dict literals)
    try:
        result = ast.literal_eval(s)
        if isinstance(result, (dict, list)):
            return result
    except (ValueError, SyntaxError, RecursionError):
        pass

    # Strategy 4: ast.literal_eval on sanitized string
    try:
        sanitized = _sanitize_json_string(s)
        result = ast.literal_eval(sanitized)
        if isinstance(result, (dict, list)):
            return result
    except (ValueError, SyntaxError, RecursionError):
        pass

    # Strategy 5: Extract JSON object from surrounding prose text.
    # This MUST run before prose regex (Strategy 6) because agent output
    # often wraps valid structured JSON in prose like "Final result:\n{...}".
    # The prose regex would match flat keys (e.g. "found_invoice": true) and
    # return a lossy flat dict, discarding the full structured JSON block
    # that the legacy per-step worker would have captured via schema validation.
    if allow_text_extract:
        extracted = _extract_json_from_text(s)
        if extracted is not None:
            return extracted

    # Strategy 6: Parse prose/markdown output (true last resort for non-JSON agent output)
    prose_result = _parse_prose_research_output(s)
    if prose_result:
        return prose_result

    return None


def _normalize_step_keys(data: Any) -> Any:
    """
    Normalize JSON keys that browser agent may return without underscores.
    Maps keys like 'gmail_invoicesearch' -> 'gmail_invoice_search'.
    Also normalizes field names like 'found_invoices' -> 'found_invoice'.
    """
    if not isinstance(data, dict):
        return data

    # Top-level step key mappings (browser removes underscores)
    step_key_map = {
        "gmail_invoicesearch": "gmail_invoice_search",
        "gmailinvoicesearch": "gmail_invoice_search",
        "gmailinvoice_search": "gmail_invoice_search",
        "gmail_contextsearch": "gmail_context_search",
        "gmailcontextsearch": "gmail_context_search",
        "gmailcontext_search": "gmail_context_search",
        "calendar_eventsearch": "calendar_event_search",
        "calendareventsearch": "calendar_event_search",
        "calendarevent_search": "calendar_event_search",
    }

    # Field name mappings within step results
    field_key_map = {
        "found_invoices": "found_invoice",
        "foundinvoice": "found_invoice",
        "foundinvoices": "found_invoice",
        "invoicedetails": "invoice_details",
        "invoice_detail": "invoice_details",
        "searchqueriestried": "search_queries_tried",
        "searchqueries": "search_queries_tried",
        "context_found": "context_found",
        "contextfound": "context_found",
        "event_found": "event_found",
        "eventfound": "event_found",
        "amountfound": "amount_found",
        "invoicenumber": "invoice_number",
        "invoiceid": "invoice_id",
        "dueon": "due_on",
        "duedate": "due_date",
        "accountcode": "account_code",
        "accountname": "account_name",
        "accountcategory": "account_category",
        "accountcategoryname": "account_category_name",
        "categoryname": "category_name",
        "taxcode": "tax_code",
        "taxtype": "tax_type",
        "vatnumber": "vat_number",
        "vatno": "vat_no",
        "taxnumber": "tax_number",
        "vendorname": "vendor_name",
        "contactname": "contact_name",
        "suppliername": "supplier_name",
        "emailsubject": "email_subject",
        "emailfrom": "email_from",
        "emaildate": "email_date",
    }

    normalized = {}
    for key, value in data.items():
        # Normalize step key (top level)
        normalized_key = step_key_map.get(key.lower().replace("_", ""), key)
        if normalized_key == key:
            # Try exact match
            normalized_key = step_key_map.get(key, key)

        # Recursively normalize nested dicts
        if isinstance(value, dict):
            normalized_value = {}
            for k, v in value.items():
                norm_k = field_key_map.get(k.lower().replace("_", ""), k)
                if norm_k == k:
                    norm_k = field_key_map.get(k, k)
                # Handle nested dicts (like invoice_details)
                if isinstance(v, dict):
                    norm_v = {}
                    for kk, vv in v.items():
                        norm_kk = field_key_map.get(kk.lower().replace("_", ""), kk)
                        if norm_kk == kk:
                            norm_kk = field_key_map.get(kk, kk)
                        norm_v[norm_kk] = vv
                    normalized_value[norm_k] = norm_v
                else:
                    normalized_value[norm_k] = v
            normalized[normalized_key] = normalized_value
        else:
            normalized[normalized_key] = value

    return normalized


def _try_parse_json(value: Any) -> Any:
    """
    Try to parse a value as JSON/dict if it's a string.
    Uses multiple parsing strategies for robustness.
    Returns the parsed dict/list or the original value if all parsing fails.
    """
    if not isinstance(value, str):
        # If already a dict, normalize keys
        if isinstance(value, dict):
            return _normalize_step_keys(value)
        return value

    # Try robust parsing on the full string
    parsed = _robust_parse(value)
    if parsed is not None:
        return _normalize_step_keys(parsed)

    # Try to extract JSON object from surrounding text
    extracted = _extract_json_from_text(value)
    if extracted is not None:
        return _normalize_step_keys(extracted)

    return value


def _extract_json_from_text(text: str) -> Any:
    """
    Extract a JSON object from text that may contain surrounding prose.
    Handles nested braces properly using bracket counting.
    """
    # Find the first opening brace
    start_idx = text.find('{')
    if start_idx == -1:
        return None

    # Use bracket counting to find the matching closing brace
    brace_count = 0
    in_string = False
    escape_next = False
    end_idx = -1

    for i, char in enumerate(text[start_idx:], start=start_idx):
        if escape_next:
            escape_next = False
            continue

        if char == '\\' and in_string:
            escape_next = True
            continue

        if char == '"' and not escape_next:
            in_string = not in_string
            continue

        if in_string:
            continue

        if char == '{':
            brace_count += 1
        elif char == '}':
            brace_count -= 1
            if brace_count == 0:
                end_idx = i
                break

    if end_idx == -1:
        return None

    json_str = text[start_idx:end_idx + 1]
    # Prevent infinite recursion with _robust_parse Strategy 5.
    # _extract_json_from_text delegates back to _robust_parse, but the delegated
    # parse must NOT attempt text-extraction again on the same substring.
    return _robust_parse(json_str, allow_text_extract=False)


def compute_confidence_from_binary_flags(step_outputs: Dict[str, Any]) -> float:
    """
    Basic confidence computation from binary flags.
    For context-aware computation, use compute_context_aware_confidence() instead.
    """
    return compute_context_aware_confidence(step_outputs, amount=None, category=None)


def compute_context_aware_confidence(
    step_outputs: Dict[str, Any],
    amount: float | None = None,
    category: str | None = None,
) -> float:
    """
    Context-aware confidence computation based on transaction characteristics.

    Key insights:
    - Transactions < £100: Invoice search is primary, context/calendar rarely needed
    - Non-travel categories: Calendar search not required
    - Travel categories: Calendar check adds value

    Confidence is based on:
    1. Did we find what we NEEDED for this transaction type?
    2. What was actually found vs what was required?
    """
    # Determine requirements based on transaction context
    is_low_value = amount is not None and amount < 100
    is_travel = category and category.lower() in ('travel', 'transport', 'flights', 'hotels', 'accommodation')

    # Define what's required for this transaction
    needs_context = not is_low_value  # Only for higher value transactions
    needs_calendar = is_travel  # Only for travel-related

    # Extract results
    gmail = step_outputs.get('gmail_invoice_search', {})
    context = step_outputs.get('gmail_context_search', {})
    calendar = step_outputs.get('calendar_event_search', {})

    # Ensure they're dicts
    gmail = gmail if isinstance(gmail, dict) else {}
    context = context if isinstance(context, dict) else {}
    calendar = calendar if isinstance(calendar, dict) else {}

    # Check what was found
    invoice_found = gmail.get('found_invoice', False)
    context_found = context.get('context_found', False)
    calendar_found = calendar.get('event_found', False)

    # Check invoice details
    invoice_details = gmail.get('invoice_details', {})
    invoice_details = invoice_details if isinstance(invoice_details, dict) else {}
    has_amount = invoice_details.get('amount_found', False)
    has_invoice_number = invoice_details.get('invoice_number') is not None

    # -------------------------------------------------------------------
    # Context-aware confidence calculation
    # -------------------------------------------------------------------
    confidence = 0.0

    # Base: Did we complete the required searches?
    if 'gmail_invoice_search' in step_outputs:
        # Invoice search is always the most important
        confidence += 0.40 if is_low_value else 0.30

    if not needs_context and 'gmail_context_search' not in step_outputs:
        # Don't penalize for skipping context search if not needed
        pass
    elif 'gmail_context_search' in step_outputs:
        confidence += 0.10

    if not needs_calendar and 'calendar_event_search' not in step_outputs:
        # Don't penalize for skipping calendar if not travel
        pass
    elif 'calendar_event_search' in step_outputs:
        confidence += 0.10

    # -------------------------------------------------------------------
    # Finding bonuses - weighted by what was NEEDED
    # -------------------------------------------------------------------
    if invoice_found:
        # Invoice found is the main success criteria
        confidence += 0.35 if is_low_value else 0.25

        # Invoice details add confidence
        if has_amount:
            confidence += 0.10
        if has_invoice_number:
            confidence += 0.05

    if context_found and needs_context:
        confidence += 0.10

    if calendar_found and needs_calendar:
        confidence += 0.15  # Calendar match is valuable for travel

    # -------------------------------------------------------------------
    # Penalties for missing required findings (but only if required!)
    # -------------------------------------------------------------------
    # If we searched but didn't find what was NEEDED, that's still useful info
    # A thorough search with no match is better than no search

    # Low-value transaction with completed search = good enough even without match
    if is_low_value and 'gmail_invoice_search' in step_outputs and not invoice_found:
        # Completed search, nothing found - still valuable (0.40 base)
        pass  # No penalty, we know there's no invoice

    # -------------------------------------------------------------------
    # Final adjustments
    # -------------------------------------------------------------------

    # Minimum floor: If we completed the primary search, at least 0.30
    if 'gmail_invoice_search' in step_outputs:
        confidence = max(confidence, 0.30)

    # Cap confidence and round to 2 decimal places
    return round(min(confidence, 0.95), 2)


def _parse_amount_value(raw: Any) -> Optional[float]:
    """Best-effort parser for currency/amount values."""
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        return float(raw)

    text = str(raw).strip()
    if not text:
        return None

    # Keep one numeric token, strip currency/symbol noise.
    cleaned = re.sub(r"[^0-9.,-]", "", text).replace(",", "")
    if not cleaned:
        return None
    try:
        return float(cleaned)
    except (TypeError, ValueError):
        return None


def _extract_candidate_amounts_from_text(text: str) -> List[float]:
    """Extract decimal-like monetary amounts from free-form notes."""
    if not text:
        return []

    matches: List[float] = []
    # Capture values like $25, GBP 18.56, 13.73.
    # Avoid plain integers without currency markers (to reduce year/id noise).
    pattern = re.compile(
        r"(?:[$£€]\s*|(?:usd|gbp|eur)\s+)([0-9]{1,6}(?:\.[0-9]{1,2})?)|([0-9]{1,6}\.[0-9]{2})",
        re.IGNORECASE,
    )
    for m1, m2 in pattern.findall(text):
        value = m1 or m2
        try:
            matches.append(float(value))
        except ValueError:
            continue
    return matches


def _classify_invoice_match_quality(
    *,
    results: List[Dict[str, Any]],
    txn_amount: Optional[float],
    invoice_found: bool,
) -> tuple[str, Optional[str], List[float]]:
    """
    Classify match quality without redefining `found_invoice`.

    Returns:
        (match_quality, match_reason, candidate_amounts)
    """
    if invoice_found:
        return "exact", "invoice_found", []

    notes_fragments: List[str] = []
    candidate_amounts: List[float] = []

    for result in results:
        if not isinstance(result, dict):
            continue
        invoice_step = result.get("gmail_invoice_search")
        if not isinstance(invoice_step, dict):
            continue

        details = invoice_step.get("invoice_details")
        if isinstance(details, dict):
            parsed_amount = _parse_amount_value(details.get("amount_found"))
            if parsed_amount is not None:
                candidate_amounts.append(round(parsed_amount, 2))

        notes = invoice_step.get("notes")
        if isinstance(notes, str) and notes.strip():
            notes_fragments.append(notes.strip())
            candidate_amounts.extend(_extract_candidate_amounts_from_text(notes))

        candidate_matches = invoice_step.get("candidate_matches")
        if isinstance(candidate_matches, list):
            for candidate in candidate_matches:
                if not isinstance(candidate, dict):
                    continue
                parsed_candidate_amount = _parse_amount_value(candidate.get("amount_found"))
                if parsed_candidate_amount is not None:
                    candidate_amounts.append(round(parsed_candidate_amount, 2))
                candidate_note = candidate.get("match_notes")
                if isinstance(candidate_note, str) and candidate_note.strip():
                    notes_fragments.append(candidate_note.strip())

    # Deduplicate while preserving stable ordering
    deduped_amounts: List[float] = []
    for amount in candidate_amounts:
        rounded = round(amount, 2)
        if rounded not in deduped_amounts:
            deduped_amounts.append(rounded)

    # Notes frequently restate the transaction target amount; when additional
    # candidate amounts exist, ignore the exact target echo.
    if txn_amount is not None and len(deduped_amounts) > 1:
        target = round(float(txn_amount), 2)
        deduped_amounts = [a for a in deduped_amounts if abs(a - target) > 0.01]

    notes_text = " ".join(notes_fragments).lower()
    has_relevant_hint = any(
        hint in notes_text
        for hint in (
            "no exact match",
            "found two relevant invoices",
            "relevant invoices",
            "date match",
            "date matches",
            "currency may differ",
        )
    )
    mentions_currency_mismatch = any(
        hint in notes_text
        for hint in ("currency may differ", "usd", "gbp", "fx", "exchange rate")
    )

    if txn_amount is not None and txn_amount > 0 and deduped_amounts:
        for candidate in deduped_amounts:
            relative_gap = abs(candidate - txn_amount) / txn_amount
            if mentions_currency_mismatch and relative_gap <= 0.15:
                return (
                    "currency_adjusted",
                    f"candidate_amount_close_with_currency_signal:{candidate}",
                    deduped_amounts,
                )
            if relative_gap <= 0.35:
                return (
                    "near",
                    f"candidate_amount_near_transaction:{candidate}",
                    deduped_amounts,
                )

    if has_relevant_hint and deduped_amounts:
        return ("near", "textual_relevant_invoices_found", deduped_amounts)

    return ("no_match", None, deduped_amounts)


def aggregate_research_results(
    results: List[Dict[str, Any]],
    amount: float | None = None,
    category: str | None = None,
) -> Dict[str, Any]:
    """
    Aggregate results from multiple research prompts.

    Args:
        results: List of research step outputs
        amount: Transaction amount (for context-aware confidence)
        category: Transaction category (for context-aware confidence)

    Returns a combined result with:
    - Overall confidence score (computed from binary flags, NOT agent confidence)
    - All found invoices/context
    - Suggested tags based on findings
    """
    aggregated = {
        'overall_confidence': 0.0,
        'invoice_found': False,
        'context_found': False,
        'calendar_event_found': False,
        'invoice_details': None,
        'context_details': None,
        'event_details': None,
        'suggested_tags': [],
        'all_results': results,
    }

    confidence_scores = []
    fallback_overall_confidences = []

    def _extract_entries(result_dict: Dict[str, Any]) -> List[Dict[str, Any]]:
        entries: List[Dict[str, Any]] = []
        nested_keys = ["gmail_invoice_search", "gmail_context_search", "calendar_event_search"]
        if any(key in result_dict for key in nested_keys):
            for key in nested_keys:
                entry = result_dict.get(key)
                if isinstance(entry, dict):
                    entries.append(entry)

        if any(
            key in result_dict
            for key in ("found_invoice", "context_found", "event_found", "confidence")
        ):
            entries.append(result_dict)

        return entries

    for result in results:
        # Try to parse string results as JSON
        if isinstance(result, str):
            result = _try_parse_json(result)

        if not isinstance(result, dict):
            continue

        outer_overall_confidence = result.get('overall_confidence')
        if isinstance(outer_overall_confidence, (int, float)):
            fallback_overall_confidences.append(float(outer_overall_confidence))

        for entry in _extract_entries(result):
            conf = entry.get('confidence', 0)
            if conf:
                confidence_scores.append(float(conf))

            if entry.get('found_invoice'):
                aggregated['invoice_found'] = True
                aggregated['invoice_details'] = entry.get('invoice_details')
                aggregated['suggested_tags'].append('invoice_found')

            if entry.get('context_found'):
                aggregated['context_found'] = True
                aggregated['context_details'] = entry.get('context_details')

            if entry.get('event_found'):
                aggregated['calendar_event_found'] = True
                aggregated['event_details'] = entry.get('event_details')
                aggregated['suggested_tags'].append('calendar_matched')

    # Calculate overall confidence from binary flags (ignoring agent's self-reported confidence)
    # Flatten results to get step outputs for binary confidence computation
    step_outputs = {}
    for result in results:
        if isinstance(result, dict):
            for key in ['gmail_invoice_search', 'gmail_context_search', 'calendar_event_search']:
                value = result.get(key)
                if isinstance(value, dict):
                    step_outputs[key] = value

    aggregated['overall_confidence'] = compute_context_aware_confidence(step_outputs, amount=amount, category=category)

    match_quality, match_reason, candidate_amounts = _classify_invoice_match_quality(
        results=results,
        txn_amount=amount,
        invoice_found=aggregated['invoice_found'],
    )
    aggregated['match_quality'] = match_quality
    if match_reason:
        aggregated['match_reason'] = match_reason
    if candidate_amounts:
        aggregated['candidate_amounts'] = candidate_amounts[:5]

    def _has_structured_candidate_evidence(raw_results: List[Dict[str, Any]]) -> bool:
        for result_item in raw_results:
            if not isinstance(result_item, dict):
                continue
            invoice_step = result_item.get("gmail_invoice_search")
            if not isinstance(invoice_step, dict):
                continue
            candidates = invoice_step.get("candidate_matches")
            if not isinstance(candidates, list):
                continue
            for candidate in candidates:
                if not isinstance(candidate, dict):
                    continue
                if candidate.get("amount_found") and candidate.get("email_date"):
                    return True
        return False

    has_candidate_evidence = _has_structured_candidate_evidence(results)

    # Conservative confidence adjustments for informative non-exact matches.
    # Keep these below graduation threshold unless we have strong invoice evidence.
    if match_quality == "currency_adjusted":
        floor = 0.60 if aggregated['invoice_found'] else (0.55 if has_candidate_evidence else 0.45)
        aggregated['overall_confidence'] = max(aggregated['overall_confidence'], floor)
        aggregated['suggested_tags'].append('currency_adjusted_match')
    elif match_quality == "near":
        floor = 0.50 if aggregated['invoice_found'] else (0.45 if has_candidate_evidence else 0.40)
        aggregated['overall_confidence'] = max(aggregated['overall_confidence'], floor)
        aggregated['suggested_tags'].append('near_match')
    aggregated['overall_confidence'] = round(float(aggregated['overall_confidence']), 2)

    # Simple binary tagging: invoice found = auto_matched, else = needs_context
    if aggregated['invoice_found']:
        aggregated['suggested_tags'].append('auto_matched')
    else:
        aggregated['suggested_tags'].append('needs_context')

    # Deduplicate tags
    aggregated['suggested_tags'] = list(set(aggregated['suggested_tags']))

    return aggregated
