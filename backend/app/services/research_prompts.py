"""
Research Prompts Service - XML-tagged templates for safe browser-use research.

Key principles:
- NEVER concatenate user data directly into prompts
- Use XML tags to clearly delimit data sections
- Escape special characters in user input
- Agent instructions are separate from data

This prevents prompt injection attacks when researching bank transactions.
"""
import html
import json as json_module
import re
from typing import List, Dict, Any, Optional
from datetime import datetime, timedelta
from dataclasses import dataclass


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
# GMAIL RESEARCH PROMPTS
# =============================================================================

GMAIL_INVOICE_SEARCH = """
You are researching a bank transaction to find matching invoices or receipts in Gmail.

<transaction>
  <vendor>{vendor_name}</vendor>
  <amount>{currency} {amount}</amount>
  <date>{transaction_date}</date>
  <reference>{reference}</reference>
  <description>{description}</description>
</transaction>

<search_parameters>
  <date_range_start>{date_range_start}</date_range_start>
  <date_range_end>{date_range_end}</date_range_end>
</search_parameters>

<instructions>
1. Navigate to Gmail (https://mail.google.com)

2. Click the search box, type this query, then PRESS ENTER:
   {vendor_name} invoice {transaction_day}

   DO NOT click any filter buttons or icons - just type and press Enter.

3. If no results, type this backup query and PRESS ENTER:
   {vendor_name} receipt {transaction_day}

4. When you find a matching email in the list:
   a. CLICK on the email to open it
   b. Read the email body for invoice details
   c. Check for any attachments (PDF invoice, etc.)

5. Extract from the opened email:
   - Email subject and sender
   - Invoice number (from body or attachment)
   - Amount (any currency is OK)

6. STOP after extracting details from one matching email.

IMPORTANT:
- Press ENTER to search, do NOT click filter/search buttons
- CLICK on email to open it before extracting details
- Mark found_invoice=true for ANY invoice from this vendor
- Currency may differ (USD invoice for GBP transaction) - normal
</instructions>

<output_format>
Return a JSON object with:
{{
  "found_invoice": true/false,
  "invoice_details": {{
    "email_subject": "...",
    "email_from": "...",
    "email_date": "...",
    "invoice_number": "...",
    "amount_found": "...",
    "attachments": ["..."]
  }},
  "search_queries_tried": ["..."],
  "notes": "Any relevant observations"
}}
</output_format>
"""


GMAIL_CONTEXT_SEARCH = """
You are gathering additional context about a high-value bank transaction from Gmail.

<transaction>
  <vendor>{vendor_name}</vendor>
  <amount>{currency} {amount}</amount>
  <date>{transaction_date}</date>
  <category>{category}</category>
  <description>{description}</description>
</transaction>

<search_parameters>
  <date_range_start>{date_range_start}</date_range_start>
  <date_range_end>{date_range_end}</date_range_end>
</search_parameters>

<instructions>
1. Navigate to Gmail (https://mail.google.com)
2. Search for any correspondence related to this transaction:
   - Booking confirmations
   - Approval emails
   - Team discussions about this expense
   - Travel itineraries (if travel-related)
3. Search queries to try:
   - {vendor_name}
   - {category} {vendor_name}
   - "{description}"
4. Look for context that explains:
   - Why this expense was made
   - Who approved it
   - What project/client it relates to
   - Any associated meetings or events
</instructions>

<output_format>
Return a JSON object with:
{{
  "context_found": true/false,
  "context_details": {{
    "purpose": "Why this expense was made",
    "project_or_client": "Related project/client if mentioned",
    "approved_by": "Who approved if mentioned",
    "related_emails": [
      {{
        "subject": "...",
        "from": "...",
        "date": "...",
        "relevance": "How this relates to the transaction"
      }}
    ]
  }},
  "notes": "Any relevant observations"
}}
</output_format>
"""


# =============================================================================
# CALENDAR RESEARCH PROMPTS
# =============================================================================

CALENDAR_EVENT_SEARCH = """
You are searching Google Calendar for events related to a bank transaction.

<transaction>
  <vendor>{vendor_name}</vendor>
  <amount>{currency} {amount}</amount>
  <date>{transaction_date}</date>
  <category>{category}</category>
  <description>{description}</description>
</transaction>

<search_parameters>
  <date_range_start>{date_range_start}</date_range_start>
  <date_range_end>{date_range_end}</date_range_end>
</search_parameters>

<instructions>
1. Navigate to Google Calendar (https://calendar.google.com)
2. Go to the date range around the transaction
3. Look for calendar events that might relate to this transaction:
   - Meetings with the vendor
   - Travel events (flights, hotels, conferences)
   - Client meetings
   - Team events
4. Search the calendar for:
   - {vendor_name}
   - Events on or around {transaction_date}
5. Extract relevant event details:
   - Event title and description
   - Attendees
   - Location
   - Any notes or attachments
</instructions>

<output_format>
Return a JSON object with:
{{
  "event_found": true/false,
  "event_details": {{
    "event_title": "...",
    "event_date": "...",
    "event_location": "...",
    "attendees": ["..."],
    "description": "...",
    "relevance": "How this event relates to the transaction"
  }},
  "notes": "Any relevant observations"
}}
</output_format>
"""


# =============================================================================
# PROMPT GENERATION
# =============================================================================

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
    prompts.append(ResearchPrompt(
        name="gmail_invoice_search",
        description=f"Search Gmail for invoice/receipt from {vendor_name}",
        prompt=GMAIL_INVOICE_SEARCH.format(**substitutions),
        required_domains=[".google.com", "mail.google.com"],
        priority=10,
    ))

    # 2. For amounts > 100, also search for context
    try:
        amount_float = float(str(amount).replace(',', ''))
        if amount_float > 100:
            prompts.append(ResearchPrompt(
                name="gmail_context_search",
                description=f"Search Gmail for context about {vendor_name} expense",
                prompt=GMAIL_CONTEXT_SEARCH.format(**substitutions),
                required_domains=[".google.com", "mail.google.com"],
                priority=5,
            ))
    except (ValueError, TypeError):
        pass

    # 3. For travel category, search calendar
    travel_categories = ['travel', 'flight', 'hotel', 'accommodation', 'transport', 'conference']
    if any(cat in category.lower() for cat in travel_categories):
        prompts.append(ResearchPrompt(
            name="calendar_event_search",
            description=f"Search Calendar for events related to {vendor_name}",
            prompt=CALENDAR_EVENT_SEARCH.format(**substitutions),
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


def _robust_parse(value: str) -> Any:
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

    # Strategy 5: Parse prose/markdown output (fallback for non-JSON agent output)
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
    return _robust_parse(json_str)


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
    needs_invoice = True  # Always need invoice search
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

    # Cap confidence
    return min(confidence, 0.95)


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
                if key in result:
                    step_outputs[key] = result[key]

    aggregated['overall_confidence'] = compute_context_aware_confidence(step_outputs, amount=amount, category=category)

    # Simple binary tagging: invoice found = auto_matched, else = needs_context
    if aggregated['invoice_found']:
        aggregated['suggested_tags'].append('auto_matched')
    else:
        aggregated['suggested_tags'].append('needs_context')

    # Deduplicate tags
    aggregated['suggested_tags'] = list(set(aggregated['suggested_tags']))

    return aggregated
