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
2. Use the search bar to search for emails related to this transaction
3. Try these search queries in order:
   - from:{vendor_name} invoice OR receipt
   - "{vendor_name}" {amount}
   - subject:invoice {vendor_name}
   - subject:receipt {vendor_name}
4. Filter results by date range: after:{date_range_start} before:{date_range_end}
5. Look for emails containing:
   - Invoice/receipt attachments (PDF, images)
   - Order confirmations
   - Payment confirmations
   - Booking confirmations
6. If you find a matching email, extract:
   - Email subject and sender
   - Invoice number if visible
   - Amount mentioned
   - Date of invoice/receipt
   - Any attachment names
</instructions>

<output_format>
Return a JSON object with:
{{
  "found_invoice": true/false,
  "confidence": 0.0-1.0,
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
  "confidence": 0.0-1.0,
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
  "confidence": 0.0-1.0,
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
    vendor_name = escape_xml(task_data.get('vendor_name', task_data.get('vendor', 'Unknown')))
    amount = escape_xml(task_data.get('amount', '0.00'))
    currency = escape_xml(task_data.get('currency', 'GBP'))
    transaction_date = task_data.get('transaction_date', task_data.get('date', ''))
    reference = escape_xml(task_data.get('reference', ''))
    description = escape_xml(task_data.get('description', ''))
    category = escape_xml(task_data.get('category', 'General'))

    # Calculate date range
    date_range_start, date_range_end = format_date_range(transaction_date)

    # Format common substitutions
    substitutions = {
        'vendor_name': vendor_name,
        'amount': amount,
        'currency': currency,
        'transaction_date': escape_xml(transaction_date),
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


def _try_parse_json(value: Any) -> Any:
    """
    Try to parse a value as JSON if it's a string.
    Returns the parsed dict/list or the original value if parsing fails.
    """
    if not isinstance(value, str):
        return value

    # Try to find JSON in the string (agent output might have surrounding text)
    try:
        # First try direct parsing
        return json_module.loads(value)
    except json_module.JSONDecodeError:
        pass

    # Try to extract JSON object with nested braces from the string
    # Agent output often has explanatory text before/after the JSON
    extracted = _extract_json_from_text(value)
    if extracted is not None:
        return extracted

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
    try:
        return json_module.loads(json_str)
    except json_module.JSONDecodeError:
        return None


def aggregate_research_results(results: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Aggregate results from multiple research prompts.

    Returns a combined result with:
    - Overall confidence score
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

    # Calculate overall confidence
    if confidence_scores:
        aggregated['overall_confidence'] = sum(confidence_scores) / len(confidence_scores)
    elif fallback_overall_confidences:
        aggregated['overall_confidence'] = (
            sum(fallback_overall_confidences) / len(fallback_overall_confidences)
        )

    # Add tags based on findings
    if aggregated['invoice_found'] and aggregated['overall_confidence'] > 0.8:
        aggregated['suggested_tags'].append('auto_matched')
    elif not aggregated['invoice_found'] and not aggregated['context_found']:
        aggregated['suggested_tags'].append('needs_context')

    # Deduplicate tags
    aggregated['suggested_tags'] = list(set(aggregated['suggested_tags']))

    return aggregated
