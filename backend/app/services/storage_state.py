"""
Storage State Converter

Converts browser context from Chrome extension format to Playwright storage_state format.
This enables browser-use to use authenticated sessions extracted from the user's browser.

Playwright storage_state format:
{
    "cookies": [...],
    "origins": [
        {"origin": "https://example.com", "localStorage": [{"name": "key", "value": "val"}]}
    ]
}

Chrome extension format:
- cookies: [{name, value, domain, path, expires, httpOnly, secure, sameSite}, ...]
- localStorage: [{origin, data: {key: value}}, ...]
"""

from typing import Any


def map_same_site(chrome_value: str | None) -> str:
    """
    Map Chrome cookie sameSite to Playwright expected values.

    Chrome sameSite values:
    - 'no_restriction' - Cookie can be sent cross-site
    - 'lax' - Cookie sent with top-level navigation and GET from third party
    - 'strict' - Cookie only sent in first-party context
    - 'unspecified' - SameSite not specified
    - None - Not set

    Playwright sameSite values:
    - 'Strict' - Equivalent to Chrome 'strict'
    - 'Lax' - Equivalent to Chrome 'lax'
    - 'None' - Equivalent to Chrome 'no_restriction'
    """
    mapping = {
        'no_restriction': 'None',
        'lax': 'Lax',
        'strict': 'Strict',
        'unspecified': 'Lax',  # Default to Lax for unspecified
        None: 'Lax',
    }
    return mapping.get(chrome_value, 'Lax')


def normalize_cookies_for_playwright(raw_cookies: list[Any]) -> list[dict[str, Any]]:
    """
    Normalize cookie records so they are safe for Playwright/browser-use storageState injection.

    Normalizations:
    - Coerce `sameSite` into Playwright-valid enum values: Strict | Lax | None
    - Ensure `url` exists when domain is present (improves cookie injection reliability)
    - Keep only cookie-like objects that include name/value/domain
    """
    normalized: list[dict[str, Any]] = []

    for raw in raw_cookies or []:
        if not isinstance(raw, dict):
            continue

        name = str(raw.get("name") or "").strip()
        value = raw.get("value")
        domain = str(raw.get("domain") or "").strip()

        if not name or value is None or not domain:
            continue

        cookie = dict(raw)

        # sameSite may arrive as Chrome-style values (`no_restriction`, `unspecified`)
        # or lowercase Playwright values. Normalize all cases.
        same_site_raw = cookie.get("sameSite")
        same_site_key: str | None
        if same_site_raw is None:
            same_site_key = None
        else:
            same_site_key = str(same_site_raw).strip()
            if not same_site_key:
                same_site_key = None
            else:
                lowered = same_site_key.lower()
                if lowered in {"strict", "lax", "none", "no_restriction", "unspecified"}:
                    same_site_key = lowered
                else:
                    same_site_key = lowered
        cookie["sameSite"] = map_same_site(same_site_key)

        # Add URL when missing so Playwright can inject host-scoped cookies deterministically.
        if not cookie.get("url"):
            host = domain.lstrip(".")
            if host:
                cookie["url"] = f"https://{host}/"

        normalized.append(cookie)

    return normalized


def convert_to_storage_state(
    cookies: list[dict[str, Any]],
    local_storage: list[dict[str, Any]],
) -> dict[str, Any]:
    """
    Convert Chrome extension data to Playwright storage_state format.

    Args:
        cookies: List of cookies from Chrome extension
            Format: [{name, value, domain, path, expires, httpOnly, secure, sameSite}, ...]
        local_storage: List of localStorage entries from Chrome extension
            Format: [{origin: "https://...", data: {key: value}}, ...]

    Returns:
        Playwright storage_state dict:
        {
            "cookies": [playwright-formatted cookies],
            "origins": [{"origin": "...", "localStorage": [{"name": k, "value": v}]}]
        }
    """
    # Build origins with localStorage
    origins: dict[str, dict[str, Any]] = {}

    for ls_entry in local_storage:
        origin = ls_entry.get('origin', '')
        if not origin:
            continue

        origins[origin] = {
            'origin': origin,
            'localStorage': [
                {'name': k, 'value': str(v)}
                for k, v in ls_entry.get('data', {}).items()
            ],
        }

    # Ensure origins exist for all cookie domains
    for cookie in cookies:
        domain = cookie.get('domain', '').lstrip('.')
        if not domain:
            continue

        # Construct origin from domain
        # Use HTTPS by default since most modern sites require it
        origin = f"https://{domain}"
        if origin not in origins:
            origins[origin] = {'origin': origin, 'localStorage': []}

    # Format cookies for Playwright with proper sameSite mapping
    playwright_cookies = []
    for cookie in cookies:
        domain = cookie.get('domain', '')
        if not domain:
            continue

        # Normalize domain: .www.example.com -> .example.com
        # This ensures cookies work across all subdomains
        normalized_domain = domain
        if domain.startswith('.www.'):
            normalized_domain = '.' + domain[5:]  # Remove 'www.' but keep leading dot
        elif domain.startswith('www.'):
            normalized_domain = '.' + domain[4:]  # Remove 'www.' and add leading dot

        playwright_cookie = {
            'name': cookie.get('name', ''),
            'value': cookie.get('value', ''),
            'domain': normalized_domain,
            'path': cookie.get('path', '/'),
            'expires': cookie.get('expires', -1),
            'httpOnly': cookie.get('httpOnly', False),
            'secure': cookie.get('secure', True),
            'sameSite': map_same_site(cookie.get('sameSite')),
        }

        # Ensure expires is a valid number
        if playwright_cookie['expires'] is None:
            playwright_cookie['expires'] = -1

        playwright_cookies.append(playwright_cookie)

    return {
        'cookies': playwright_cookies,
        'origins': list(origins.values()),
    }


def validate_storage_state(storage_state: dict[str, Any]) -> tuple[bool, str | None]:
    """
    Validate a storage_state dict for Playwright compatibility.

    Returns:
        Tuple of (is_valid, error_message)
    """
    if not isinstance(storage_state, dict):
        return False, "storage_state must be a dict"

    if 'cookies' not in storage_state:
        return False, "storage_state missing 'cookies' key"

    if 'origins' not in storage_state:
        return False, "storage_state missing 'origins' key"

    if not isinstance(storage_state['cookies'], list):
        return False, "'cookies' must be a list"

    if not isinstance(storage_state['origins'], list):
        return False, "'origins' must be a list"

    # Validate cookie structure
    for i, cookie in enumerate(storage_state['cookies']):
        if not isinstance(cookie, dict):
            return False, f"Cookie {i} is not a dict"

        required_fields = ['name', 'value', 'domain']
        for field in required_fields:
            if field not in cookie:
                return False, f"Cookie {i} missing required field '{field}'"

        # Validate sameSite value
        same_site = cookie.get('sameSite')
        if same_site and same_site not in ['Strict', 'Lax', 'None']:
            return False, f"Cookie {i} has invalid sameSite value: {same_site}"

    # Validate origins structure
    for i, origin in enumerate(storage_state['origins']):
        if not isinstance(origin, dict):
            return False, f"Origin {i} is not a dict"

        if 'origin' not in origin:
            return False, f"Origin {i} missing 'origin' field"

        if 'localStorage' not in origin:
            return False, f"Origin {i} missing 'localStorage' field"

        if not isinstance(origin['localStorage'], list):
            return False, f"Origin {i} 'localStorage' must be a list"

    return True, None


def filter_cookies_for_domains(
    cookies: list[dict[str, Any]],
    allowed_domains: list[str],
) -> list[dict[str, Any]]:
    """
    Filter cookies to only include those for allowed domains.

    Args:
        cookies: List of cookies
        allowed_domains: List of allowed domain patterns (e.g., ['.google.com', '.slack.com'])

    Returns:
        Filtered list of cookies
    """
    filtered = []

    for cookie in cookies:
        cookie_domain = cookie.get('domain', '').lstrip('.')
        if not cookie_domain:
            continue

        # Check if cookie domain matches any allowed domain
        for allowed in allowed_domains:
            allowed_clean = allowed.lstrip('.')
            if cookie_domain == allowed_clean or cookie_domain.endswith('.' + allowed_clean):
                filtered.append(cookie)
                break

    return filtered


def merge_storage_states(
    base: dict[str, Any],
    overlay: dict[str, Any],
) -> dict[str, Any]:
    """
    Merge two storage states, with overlay taking precedence.

    Useful for combining cached storage state with fresh context from extension.
    """
    # Merge cookies (overlay cookies override base cookies with same domain/name)
    cookies_map: dict[tuple[str, str], dict] = {}

    for cookie in base.get('cookies', []):
        key = (cookie.get('domain', ''), cookie.get('name', ''))
        cookies_map[key] = cookie

    for cookie in overlay.get('cookies', []):
        key = (cookie.get('domain', ''), cookie.get('name', ''))
        cookies_map[key] = cookie

    merged_cookies = list(cookies_map.values())

    # Merge origins (overlay localStorage entries override base entries)
    origins_map: dict[str, dict] = {}

    for origin in base.get('origins', []):
        origin_key = origin.get('origin', '')
        if origin_key:
            origins_map[origin_key] = origin.copy()

    for origin in overlay.get('origins', []):
        origin_key = origin.get('origin', '')
        if not origin_key:
            continue

        if origin_key in origins_map:
            # Merge localStorage entries
            existing_ls = {item['name']: item['value'] for item in origins_map[origin_key].get('localStorage', [])}
            for item in origin.get('localStorage', []):
                existing_ls[item['name']] = item['value']
            origins_map[origin_key]['localStorage'] = [
                {'name': k, 'value': v} for k, v in existing_ls.items()
            ]
        else:
            origins_map[origin_key] = origin.copy()

    return {
        'cookies': merged_cookies,
        'origins': list(origins_map.values()),
    }
