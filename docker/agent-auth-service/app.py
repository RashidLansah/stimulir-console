import asyncio
import json
import os
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field
from playwright.async_api import async_playwright, Browser, BrowserContext, Page, Playwright


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _is_xero_authenticated(final_url: str | None) -> bool:
    if not final_url:
        return False
    url = final_url.lower()
    if "login.xero.com" in url:
        return False
    if "/identity/user/login" in url:
        return False
    if "go.xero.com" in url or "app.xero.com" in url:
        return True
    return False


def _is_google_authenticated(final_url: str | None) -> bool:
    if not final_url:
        return False
    url = final_url.lower()
    if "accounts.google.com" in url:
        return False
    if "mail.google.com" in url or "calendar.google.com" in url:
        return True
    return False


def _detect_blocked_reason(final_url: str | None, page_html: str | None) -> Optional[str]:
    url = (final_url or "").lower()
    html = (page_html or "").lower()

    # MFA/verification flows are typically on login.xero.com but not the plain login page.
    if (
        "/identity/user/challenge" in url
        or "/identity/user/verification" in url
        or "verification code" in html
        or "security code" in html
        or "two-factor" in html
        or "two factor" in html
        or "authenticator" in html
        or "enter the code" in html
    ):
        return "mfa_required"

    # Explicit invalid-credentials errors.
    if "your email or password is incorrect" in html or "email or password is incorrect" in html:
        return "invalid_credentials"

    if (
        "errors.edgesuite.net" in url
        or "reference #" in html
        or "you don't have permission to access" in html
        or "you do not have permission to access" in html
        or "access denied" in html
        or "akamai" in html
        or "edgesuite" in html
        or "captcha" in html
        or "bot detection" in html
        or "challenge" in html
    ):
        return "waf_block"
    if "login.xero.com" in url or "/identity/user/login" in url:
        return "login_wall"
    return None


def _detect_google_blocked_reason(final_url: str | None, page_html: str | None) -> Optional[str]:
    url = (final_url or "").lower()
    html = (page_html or "").lower()

    # Google often shows this when automation/browser fingerprint is blocked.
    # This is not a credential typo and should not be surfaced as invalid credentials.
    if "this browser or app may not be secure" in html:
        return "waf_block"

    if "accounts.google.com" in url:
        if (
            "/challenge/" in url
            or "/v3/signin/challenge" in url
            or "two-step verification" in html
            or "verify it’s you" in html
            or "confirm it’s you" in html
        ):
            return "mfa_required"
        if "wrong password" in html or "couldn’t sign you in" in html or "couldn't sign you in" in html:
            return "invalid_credentials"
        return "login_wall"

    if (
        "access denied" in html
        or "captcha" in html
        or "unusual traffic" in html
        or "try again later" in html
        or "challenge" in html
    ):
        return "waf_block"
    return None


def _provider_entry_url(provider: str) -> str:
    if provider == "google":
        return "https://mail.google.com/mail/u/0/#inbox"
    return "https://go.xero.com/"


def _provider_login_url(provider: str) -> str:
    if provider == "google":
        # Open the canonical Gmail sign-in entrypoint.
        return "https://accounts.google.com/signin/v2/identifier?service=mail&continue=https%3A%2F%2Fmail.google.com%2Fmail%2Fu%2F0%2F#identifier"
    return "https://login.xero.com/identity/user/login"


def _provider_label(provider: str) -> str:
    if provider == "google":
        return "Google"
    return "Xero"


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return str(raw).strip().lower() in {"1", "true", "yes", "on"}


@dataclass
class AuthSession:
    session_id: str
    provider: str
    business_profile_id: str
    created_at: datetime
    expires_at: datetime
    browser: Browser
    context: BrowserContext
    page: Page


class SessionCreateRequest(BaseModel):
    provider: str = Field(default="xero")
    business_profile_id: str
    # Seed cookies to try and reuse an existing session (session-only).
    cookies: Optional[list[dict[str, Any]]] = None


class SessionCreateResponse(BaseModel):
    session_id: str
    provider: str
    viewer_url: str
    expires_at: datetime


class SessionStatusResponse(BaseModel):
    session_id: str
    provider: str
    final_url: Optional[str] = None
    authenticated: bool
    blocked_reason: Optional[str] = None
    expires_at: datetime


class SessionCompleteResponse(BaseModel):
    session_id: str
    provider: str
    authenticated: bool
    final_url: Optional[str] = None
    blocked_reason: Optional[str] = None
    cookies: list[dict[str, Any]] = []
    storage_state: Optional[dict[str, Any]] = None
    completed_at: datetime


app = FastAPI(title="Agent Auth Service", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL", "http://localhost:8893").rstrip("/")
NOVNC_PUBLIC_PORT = int(os.getenv("NOVNC_PUBLIC_PORT", "6083"))
SESSION_TTL_SECONDS = int(os.getenv("AUTH_SESSION_TTL_SECONDS", "1800"))  # 30 minutes
# Keep assisted fill opt-in for Xero; default is manual-browser-first.
XERO_ASSISTED_FILL_ENABLED = _env_bool("XERO_ASSISTED_FILL_ENABLED", False)

_playwright: Optional[Playwright] = None
_sessions: Dict[str, AuthSession] = {}
_lock = asyncio.Lock()

# Best-effort parsing for where an MFA code was sent (masked email/phone).
_MASKED_EMAIL_RE = re.compile(r"([a-z0-9._%+-])[a-z0-9._%+-]*(@[a-z0-9.-]+\\.[a-z]{2,})", re.IGNORECASE)
_MASKED_PHONE_RE = re.compile(r"(?:ending\\s+in\\s+|\\*\\*\\*\\s*)(\\d{2,4})", re.IGNORECASE)


async def _get_playwright() -> Playwright:
    global _playwright
    if _playwright is None:
        _playwright = await async_playwright().start()
    return _playwright


async def _cleanup_session(session_id: str) -> None:
    sess = _sessions.pop(session_id, None)
    if not sess:
        return
    try:
        await sess.context.close()
    except Exception:
        pass
    try:
        await sess.browser.close()
    except Exception:
        pass


async def _ensure_not_expired(sess: AuthSession) -> None:
    if sess.expires_at <= _utcnow():
        await _cleanup_session(sess.session_id)
        raise HTTPException(status_code=410, detail="session expired")


async def _create_xero_session(business_profile_id: str, cookies: Optional[list[dict[str, Any]]]) -> AuthSession:
    pw = await _get_playwright()
    browser = await pw.chromium.launch(
        headless=False,
        args=[
            "--no-sandbox",
            "--disable-setuid-sandbox",
            "--disable-dev-shm-usage",
            "--disable-gpu",
            "--window-size=1280,800",
        ],
    )
    context = await browser.new_context(viewport={"width": 1280, "height": 800})
    if cookies:
        try:
            await context.add_cookies(cookies)
        except Exception:
            # Cookie formats can drift; treat as best-effort seed.
            pass
    page = await context.new_page()
    try:
        await page.goto("https://go.xero.com/", wait_until="domcontentloaded")
    except TypeError:
        await page.goto("https://go.xero.com/")
    await asyncio.sleep(1.0)

    now = _utcnow()
    session_id = str(uuid.uuid4())
    return AuthSession(
        session_id=session_id,
        provider="xero",
        business_profile_id=business_profile_id,
        created_at=now,
        expires_at=now + timedelta(seconds=SESSION_TTL_SECONDS),
        browser=browser,
        context=context,
        page=page,
    )


async def _create_google_session(business_profile_id: str, cookies: Optional[list[dict[str, Any]]]) -> AuthSession:
    pw = await _get_playwright()
    browser = await pw.chromium.launch(
        headless=False,
        ignore_default_args=["--enable-automation"],
        args=[
            "--no-sandbox",
            "--disable-setuid-sandbox",
            "--disable-dev-shm-usage",
            "--disable-gpu",
            "--window-size=1920,1080",
            "--start-maximized",
            "--disable-blink-features=AutomationControlled",
        ],
    )
    context = await browser.new_context(
        viewport=None,
        locale="en-GB",
        timezone_id="Europe/London",
        user_agent=(
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/133.0.0.0 Safari/537.36"
        ),
    )
    await context.add_init_script(
        "Object.defineProperty(navigator, 'webdriver', { get: () => undefined });"
    )
    if cookies:
        try:
            await context.add_cookies(cookies)
        except Exception:
            pass
    page = await context.new_page()
    entry_url = _provider_entry_url("google")
    try:
        await page.goto(entry_url, wait_until="domcontentloaded")
    except TypeError:
        await page.goto(entry_url)
    await asyncio.sleep(1.0)

    now = _utcnow()
    session_id = str(uuid.uuid4())
    return AuthSession(
        session_id=session_id,
        provider="google",
        business_profile_id=business_profile_id,
        created_at=now,
        expires_at=now + timedelta(seconds=SESSION_TTL_SECONDS),
        browser=browser,
        context=context,
        page=page,
    )


def _viewer_url_for_session(session_id: str) -> str:
    return f"{PUBLIC_BASE_URL}/sessions/{session_id}"


async def _xero_auth_snapshot(sess: AuthSession) -> tuple[Optional[str], Optional[str], Optional[str], bool]:
    """Return (final_url, page_html, blocked_reason, authenticated) best-effort."""
    final_url: Optional[str]
    try:
        final_url = sess.page.url
    except Exception:
        final_url = None

    page_html: Optional[str]
    try:
        page_html = await sess.page.content()
    except Exception:
        page_html = None

    blocked = _detect_blocked_reason(final_url, page_html)
    authenticated = _is_xero_authenticated(final_url) and blocked is None
    return final_url, page_html, blocked, authenticated


async def _google_auth_snapshot(sess: AuthSession) -> tuple[Optional[str], Optional[str], Optional[str], bool]:
    final_url: Optional[str]
    try:
        final_url = sess.page.url
    except Exception:
        final_url = None

    page_html: Optional[str]
    try:
        page_html = await sess.page.content()
    except Exception:
        page_html = None

    blocked = _detect_google_blocked_reason(final_url, page_html)
    authenticated = _is_google_authenticated(final_url) and blocked is None
    return final_url, page_html, blocked, authenticated


async def _auth_snapshot(sess: AuthSession) -> tuple[Optional[str], Optional[str], Optional[str], bool]:
    if sess.provider == "google":
        return await _google_auth_snapshot(sess)
    return await _xero_auth_snapshot(sess)


async def _xero_extract_mfa_hint(sess: AuthSession) -> Optional[str]:
    """Best-effort extraction of where MFA was sent (masked email/phone)."""
    try:
        text = await sess.page.inner_text("body")
    except Exception:
        return None
    if not text:
        return None
    lower = text.lower()

    m = _MASKED_EMAIL_RE.search(lower)
    if m:
        return f"Check your email: {m.group(1)}***{m.group(2)}"

    p = _MASKED_PHONE_RE.search(lower)
    if p:
        return f"Check your phone (ending in {p.group(1)})"

    if "authenticator" in lower:
        return "Check your authenticator app"
    if "push notification" in lower or "approve sign-in" in lower:
        return "Approve the sign-in request on your device"
    return None


async def _google_extract_mfa_hint(sess: AuthSession) -> Optional[str]:
    """Best-effort extraction of Google challenge instructions."""
    try:
        text = await sess.page.inner_text("body")
    except Exception:
        return None
    if not text:
        return None
    lower = text.lower()

    m = _MASKED_EMAIL_RE.search(lower)
    if m:
        return f"Check your email: {m.group(1)}***{m.group(2)}"

    p = _MASKED_PHONE_RE.search(lower)
    if p:
        return f"Check your phone (ending in {p.group(1)})"

    if "google prompt" in lower or "tap yes on your phone" in lower:
        return "Approve the Google prompt on your phone"
    if "authenticator" in lower:
        return "Check your authenticator app"
    if "backup code" in lower:
        return "Use a Google backup code"
    return None


@app.get("/health")
async def health() -> dict:
    return {"status": "ok", "service": "agent-auth-service", "version": "0.1.0"}


@app.post("/sessions", response_model=SessionCreateResponse)
async def create_session(req: SessionCreateRequest) -> SessionCreateResponse:
    provider = (req.provider or "").lower()
    if provider not in {"xero", "google"}:
        raise HTTPException(status_code=400, detail="unsupported provider")

    async with _lock:
        if provider == "google":
            sess = await _create_google_session(req.business_profile_id, req.cookies)
        else:
            sess = await _create_xero_session(req.business_profile_id, req.cookies)
        _sessions[sess.session_id] = sess
        return SessionCreateResponse(
            session_id=sess.session_id,
            provider=sess.provider,
            viewer_url=_viewer_url_for_session(sess.session_id),
            expires_at=sess.expires_at,
        )


@app.get("/sessions/{session_id}/status", response_model=SessionStatusResponse)
async def session_status(session_id: str) -> SessionStatusResponse:
    sess = _sessions.get(session_id)
    if not sess:
        raise HTTPException(status_code=404, detail="session not found")
    await _ensure_not_expired(sess)

    final_url, page_html, blocked, authenticated = await _auth_snapshot(sess)
    return SessionStatusResponse(
        session_id=session_id,
        provider=sess.provider,
        final_url=final_url,
        authenticated=authenticated,
        blocked_reason=blocked,
        expires_at=sess.expires_at,
    )


@app.post("/sessions/{session_id}/complete", response_model=SessionCompleteResponse)
async def complete_session(session_id: str) -> SessionCompleteResponse:
    sess = _sessions.get(session_id)
    if not sess:
        raise HTTPException(status_code=404, detail="session not found")
    await _ensure_not_expired(sess)

    final_url, page_html, blocked, authenticated = await _auth_snapshot(sess)

    cookies: list[dict[str, Any]] = []
    try:
        cookies = await sess.context.cookies()
    except Exception:
        cookies = []
    storage_state: Optional[dict[str, Any]] = None
    try:
        state = await sess.context.storage_state()
        if isinstance(state, dict):
            storage_state = {
                "cookies": state.get("cookies") or cookies,
                "origins": state.get("origins") or [],
            }
    except Exception:
        storage_state = {
            "cookies": cookies,
            "origins": [],
        }

    # Close immediately on complete; backend will persist cookies and re-run automation.
    await _cleanup_session(session_id)

    return SessionCompleteResponse(
        session_id=session_id,
        provider=sess.provider,
        authenticated=authenticated,
        final_url=final_url,
        blocked_reason=blocked,
        cookies=cookies,
        storage_state=storage_state,
        completed_at=_utcnow(),
    )


@app.post("/sessions/{session_id}/cancel")
async def cancel_session(session_id: str) -> dict:
    if session_id not in _sessions:
        return {"status": "missing"}
    await _cleanup_session(session_id)
    return {"status": "cancelled"}


def _render_takeover_page(session_id: str) -> str:
    # Stimulir theme tokens (keep in sync with app branding).
    return f"""<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8"/>
    <meta name="viewport" content="width=device-width,initial-scale=1,minimum-scale=1,maximum-scale=1,user-scalable=no,viewport-fit=cover"/>
    <title>Stimulir Managed Auth</title>
    <style>
      :root {{
        --st-primary: #c9a07a;
        --st-accent: #FFB700;
        --st-ink: #0b1220;
        --st-muted: #6b7280;
        --st-border: rgba(15, 23, 42, 0.10);
        --st-bg: #ffffff;
        --st-soft: rgba(201, 160, 122, 0.10);
      }}
      html, body {{ height: 100%; background: radial-gradient(1200px 600px at 20% 0%, var(--st-soft), transparent 60%), var(--st-bg); color: var(--st-ink); margin: 0; font-family: ui-sans-serif, system-ui, -apple-system, Segoe UI, Roboto, Helvetica, Arial, \"Apple Color Emoji\", \"Segoe UI Emoji\"; -webkit-text-size-adjust: 100%; touch-action: manipulation; }}
      .wrap {{ height: 100%; display: flex; flex-direction: column; }}
      .top {{ display:flex; align-items:center; justify-content:space-between; padding: 14px 18px; border-bottom: 1px solid var(--st-border); backdrop-filter: blur(8px); background: rgba(255,255,255,0.9); }}
      .brand {{ display:flex; gap: 10px; align-items:center; }}
      .mark {{ width: 12px; height: 12px; border-radius: 999px; background: var(--st-accent); box-shadow: 0 0 0 4px rgba(255,183,0,0.15); }}
      .title {{ font-weight: 700; letter-spacing: -0.01em; }}
      .sub {{ font-size: 12px; color: var(--st-muted); }}
      .btn {{ appearance:none; border:1px solid var(--st-border); background: white; padding: 8px 10px; border-radius: 10px; font-weight: 600; cursor: pointer; }}
      .btn.primary {{ border-color: rgba(201,160,122,0.35); background: linear-gradient(180deg, rgba(201,160,122,0.22), rgba(201,160,122,0.10)); }}
      .btn:disabled {{ opacity: 0.5; cursor: not-allowed; }}
      .main {{ flex: 1; display: grid; grid-template-columns: 390px 1fr; gap: 14px; padding: 14px; }}
      .card {{ border: 1px solid var(--st-border); border-radius: 14px; background: rgba(255,255,255,0.9); overflow: hidden; }}
      .card .hd {{ padding: 12px 12px; border-bottom: 1px solid var(--st-border); }}
      .card .bd {{ padding: 12px 12px; }}
      .steps {{ display:flex; flex-direction: column; gap: 10px; font-size: 13px; color: var(--st-ink); }}
      .step {{ display:flex; gap: 10px; align-items:flex-start; }}
      .n {{ width: 22px; height: 22px; border-radius: 999px; background: rgba(201,160,122,0.18); display:flex; align-items:center; justify-content:center; font-weight: 700; }}
      .muted {{ color: var(--st-muted); font-size: 12px; }}
      iframe {{ width: 100%; height: calc(100vh - 120px); border: 0; background: #0b1220; }}
      .status {{ font-size: 12px; color: var(--st-muted); }}
      .field {{ display:flex; flex-direction: column; gap: 6px; margin-top: 10px; }}
      label {{ font-size: 12px; color: var(--st-muted); }}
      input {{ border: 1px solid var(--st-border); border-radius: 10px; padding: 10px 12px; font-size: 14px; outline: none; }}
      input:focus {{ box-shadow: 0 0 0 4px rgba(201,160,122,0.18); border-color: rgba(201,160,122,0.45); }}
      .row {{ display:flex; gap: 10px; align-items:center; flex-wrap: wrap; margin-top: 10px; }}
      .pill {{ display:inline-flex; align-items:center; gap: 6px; padding: 6px 10px; border-radius: 999px; border: 1px solid var(--st-border); font-size: 12px; color: var(--st-muted); background: rgba(255,255,255,0.75); }}
      .warn {{ border-color: rgba(245,158,11,0.35); background: rgba(245,158,11,0.10); color: rgba(146,64,14,1); }}
      .ok {{ border-color: rgba(34,197,94,0.35); background: rgba(34,197,94,0.10); color: rgba(21,128,61,1); }}
      .hide {{ display:none; }}
      @media (max-width: 980px) {{
        .main {{ grid-template-columns: 1fr; }}
        iframe {{ height: 65vh; }}
      }}
    </style>
  </head>
  <body>
    <div class="wrap">
        <div class="top">
        <div class="brand">
          <div class="mark"></div>
          <div>
            <div class="title">Stimulir Managed Auth</div>
            <div class="sub">Credentials are entered by you.</div>
          </div>
        </div>
	        <div style="display:flex; gap: 10px; align-items:center;">
	          <button class="btn" id="btnRefresh">Reload status</button>
	          <button class="btn primary" id="btnDone">I'm logged in</button>
	        </div>
      </div>
        <div class="main">
      <div class="card">
          <div class="hd">
            <div style="font-weight:700;">Takeover steps</div>
            <div class="muted">Provider: Xero</div>
          </div>
          <div class="bd">
            <div class="steps">
              <div class="step"><div class="n">1</div><div><div>Login (assisted fill)</div><div class="muted">Type credentials here. They are used only to fill the login form and are never stored.</div></div></div>
              <div class="step"><div class="n">2</div><div><div>Confirm you reach Xero dashboard</div><div class="muted">We’ll probe `go.xero.com` to verify.</div></div></div>
              <div class="step"><div class="n">3</div><div><div>Snapshot session</div><div class="muted">This saves cookies for automation reuse.</div></div></div>
              <div class="step"><div class="n">4</div><div><div>Return to Stimulir and click “Resume Automation”</div><div class="muted">The worker will re-run with refreshed session.</div></div></div>
            </div>
            <div style="margin-top: 14px;" class="status" id="status">Status: loading…</div>
            <div style="margin-top: 6px;" class="status" id="streamStatus">Stream: checking…</div>

            <div style="margin-top: 12px;" class="pill" id="authModePill">Auth policy: session_only (assisted fill)</div>

            <div class="field">
              <label for="email">Email</label>
              <input id="email" type="email" autocomplete="username" placeholder="you@company.com"/>
            </div>
            <div class="field">
              <label for="password">Password</label>
              <input id="password" type="password" autocomplete="current-password" placeholder="••••••••"/>
            </div>
            <div class="row">
              <button class="btn primary" id="btnAssistLogin">Sign in</button>
              <button class="btn" id="btnKeyboard">Keyboard test</button>
              <button class="btn" id="btnBack">Back to Xero</button>
            </div>

            <div id="mfaBox" class="hide" style="margin-top: 12px;">
              <div class="pill warn" id="mfaHint">MFA required</div>
              <div class="field">
                <label for="mfaCode">Verification code</label>
                <input id="mfaCode" type="text" inputmode="numeric" autocomplete="one-time-code" placeholder="123456"/>
              </div>
              <div class="row">
                <button class="btn primary" id="btnAssistMfa">Submit code</button>
                <button class="btn" id="btnMfaRefresh">I approved push, recheck</button>
              </div>
              <div class="muted" style="margin-top: 8px;">If this flow doesn’t match what you see, click “Open remote browser”.</div>
            </div>
          </div>
        </div>
        <div class="card">
          <div class="hd">
            <div style="font-weight:700;">Remote browser</div>
            <div class="muted">If the view is blank, wait 5–10 seconds and refresh status.</div>
          </div>
          <iframe id="vncFrame"></iframe>
        </div>
      </div>
    </div>
    <script>
      const sessionId = {json.dumps(session_id)};
      const vnc = document.getElementById('vncFrame');
      const statusEl = document.getElementById('status');
      const baseHost = window.location.hostname;
      const mfaBox = document.getElementById('mfaBox');
      const mfaHint = document.getElementById('mfaHint');

	      // noVNC is a fallback surface: only connect when needed (MFA / UI drift).
	      function ensureRemoteOpen() {{
	        if (vnc.src) return;
	        const proto = window.location.protocol === 'https:' ? 'https:' : 'http:';
	        vnc.src = `${{proto}}//${{baseHost}}:{NOVNC_PUBLIC_PORT}/vnc.html?autoconnect=true&reconnect=true&resize=remote&path=websockify&host=${{baseHost}}&port={NOVNC_PUBLIC_PORT}`;
	      }}

      async function refreshStatus() {{
        try {{
          const resp = await fetch(`/sessions/${{sessionId}}/status`, {{ headers: {{'accept':'application/json'}} }});
          if (!resp.ok) {{
            statusEl.textContent = `Status: error (${{resp.status}})`;
            return;
          }}
          const data = await resp.json();
          if (data.authenticated) {{
            statusEl.textContent = 'Auth: authenticated';
            mfaBox.classList.add('hide');
          }} else {{
            const reason = data.blocked_reason ? String(data.blocked_reason) : '';
            statusEl.textContent = reason ? `Auth: unauthenticated (blocked: ${{reason}})` : 'Auth: unauthenticated';
            if (data.blocked_reason === 'mfa_required') {{
              mfaBox.classList.remove('hide');
              ensureRemoteOpen();
            }}
          }}
        }} catch (e) {{
          statusEl.textContent = 'Status: error (' + String(e) + ')';
        }}
      }}

      async function keyboardTest() {{
        try {{
          const resp = await fetch(`/sessions/${{sessionId}}/debug/keyboard-test`, {{ method: 'POST' }});
          if (!resp.ok) {{
            statusEl.textContent = `Keyboard test failed (${{resp.status}})`;
            return;
          }}
          ensureRemoteOpen();
          statusEl.textContent = 'Keyboard test opened in remote browser.';
        }} catch (e) {{
          statusEl.textContent = 'Keyboard test failed: ' + String(e);
        }}
      }}

      async function backToXero() {{
        try {{
          const resp = await fetch(`/sessions/${{sessionId}}/debug/open-xero-login`, {{ method: 'POST' }});
          if (!resp.ok) {{
            statusEl.textContent = `Back to Xero failed (${{resp.status}})`;
            return;
          }}
          ensureRemoteOpen();
          statusEl.textContent = 'Opened Xero login in remote browser.';
        }} catch (e) {{
          statusEl.textContent = 'Back to Xero failed: ' + String(e);
        }}
      }}

      async function assistedLogin() {{
        const email = (document.getElementById('email').value || '').trim();
        const password = document.getElementById('password').value || '';
        if (!email || !password) {{
          statusEl.textContent = 'Enter email and password first.';
          return;
        }}
        statusEl.textContent = 'Signing in…';
        try {{
          const resp = await fetch(`/sessions/${{sessionId}}/assisted-login`, {{
            method: 'POST',
            headers: {{ 'content-type': 'application/json' }},
            body: JSON.stringify({{ email, password }})
          }});
          const data = await resp.json();
          if (!resp.ok) {{
            statusEl.textContent = `Sign-in failed: ${{data?.detail || resp.status}}`;
            return;
          }}
          if (data.authenticated) {{
            statusEl.textContent = 'Signed in. Click “I’m logged in”.';
            mfaBox.classList.add('hide');
          }} else {{
            const reason = data.blocked_reason || 'unknown';
            statusEl.textContent = 'Not authenticated yet.';
            if (reason === 'mfa_required') {{
              mfaBox.classList.remove('hide');
              if (data.mfa_hint) {{
                mfaHint.textContent = `MFA required: ${{data.mfa_hint}}`;
              }} else {{
                mfaHint.textContent = 'MFA required';
              }}
              ensureRemoteOpen();
            }} else if (reason === 'invalid_credentials') {{
              mfaBox.classList.add('hide');
              statusEl.textContent = 'Xero rejected credentials. Try remote browser + clipboard.';
              ensureRemoteOpen();
            }} else {{
              mfaBox.classList.add('hide');
            }}
          }}
        }} catch (e) {{
          statusEl.textContent = 'Sign-in failed: ' + String(e);
        }} finally {{
          // Clear password quickly; never persist it longer than needed.
          document.getElementById('password').value = '';
        }}
      }}

      async function assistedMfa() {{
        const code = (document.getElementById('mfaCode').value || '').trim();
        if (!code) {{
          statusEl.textContent = 'Enter the verification code first.';
          return;
        }}
        statusEl.textContent = 'Submitting code…';
        try {{
          const resp = await fetch(`/sessions/${{sessionId}}/assisted-mfa`, {{
            method: 'POST',
            headers: {{ 'content-type': 'application/json' }},
            body: JSON.stringify({{ code }})
          }});
          const data = await resp.json();
          if (!resp.ok) {{
            statusEl.textContent = `MFA submit failed: ${{data?.detail || resp.status}}`;
            ensureRemoteOpen();
            return;
          }}
          if (data.authenticated) {{
            statusEl.textContent = `MFA complete. Click “Snapshot session”.`;
            mfaBox.classList.add('hide');
          }} else {{
            statusEl.textContent = `Still not authenticated (reason=${{data.blocked_reason || 'unknown'}}).`;
            ensureRemoteOpen();
          }}
        }} catch (e) {{
          statusEl.textContent = 'MFA submit failed: ' + String(e);
          ensureRemoteOpen();
        }} finally {{
          document.getElementById('mfaCode').value = '';
        }}
      }}

	      function refreshStreamStatus() {{
	        const wsProto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
	        const wsUrl = `${{wsProto}}//${{baseHost}}:{NOVNC_PUBLIC_PORT}/websockify`;
	        try {{
	          const ws = new WebSocket(wsUrl);
	          const startedAt = Date.now();
          ws.onopen = () => {{
            // We intentionally close immediately; this is a reachability probe.
	            ws.close();
	            const dt = Date.now() - startedAt;
	            const extra = document.getElementById('streamStatus');
	            if (extra) extra.textContent = 'Stream: reachable (' + String(dt) + 'ms)';
	          }};
          ws.onerror = () => {{
            const extra = document.getElementById('streamStatus');
            if (extra) extra.textContent = 'Stream: unreachable (websocket error)';
          }};
        }} catch (_e) {{
          const extra = document.getElementById('streamStatus');
          if (extra) extra.textContent = 'Stream: unreachable (exception)';
        }}
      }}

      async function complete() {{
        try {{
          statusEl.textContent = 'Completing…';
          const resp = await fetch(`/sessions/${{sessionId}}/complete`, {{ method: 'POST' }});
          const data = await resp.json();
          if (!resp.ok) {{
            statusEl.textContent = `Complete failed: ${{data?.detail || resp.status}}`;
            return;
          }}
          if (data.authenticated) {{
            statusEl.textContent = `Completed: authenticated. Return to Stimulir and click “Resume Automation”.`;
          }} else {{
            statusEl.textContent = 'Completed: still unauthenticated (' + String(data.blocked_reason || 'unknown') + '). You may need to retry login.';
          }}
        }} catch (e) {{
          statusEl.textContent = 'Complete failed: ' + String(e);
        }}
      }}

      document.getElementById('btnRefresh').addEventListener('click', refreshStatus);
      document.getElementById('btnDone').addEventListener('click', complete);
      document.getElementById('btnKeyboard').addEventListener('click', keyboardTest);
      document.getElementById('btnBack').addEventListener('click', backToXero);
      document.getElementById('btnAssistLogin').addEventListener('click', assistedLogin);
      document.getElementById('btnAssistMfa').addEventListener('click', assistedMfa);
      document.getElementById('btnMfaRefresh').addEventListener('click', refreshStatus);
      refreshStatus();
      refreshStreamStatus();
      setInterval(refreshStatus, 5000);
      setInterval(refreshStreamStatus, 5000);
    </script>
  </body>
</html>"""


def _render_takeover_page_v2(
    session_id: str,
    provider: str = "xero",
    return_url: Optional[str] = None,
    mobile: bool = False,
) -> str:
    """Render the takeover UI.

    Keep this implementation free of Python f-string interpolation to avoid
    accidental `{...}` evaluation from embedded JS/CSS, which can cause runtime
    500s that present as "Internal Server Error" in the embedded iframe.
    """
    normalized_provider = "google" if str(provider).strip().lower() == "google" else "xero"
    provider_label = _provider_label(normalized_provider)
    assisted_disabled = normalized_provider == "xero" and not XERO_ASSISTED_FILL_ENABLED
    login_mode_title = "Manual Xero login (recommended)" if assisted_disabled else "Assisted fill"
    policy_mode_label = "session_only (manual)" if assisted_disabled else "session_only (assisted fill)"
    manual_hint = (
        f"Assisted credential fill is disabled for {provider_label}. "
        "Use the remote browser to sign in. Run Keyboard test first if key mapping looks off. "
        "If Caps Lock or key mapping is unreliable, use Fill in browser (no submit) and then "
        "click Sign in inside the remote browser."
        if assisted_disabled
        else ""
    )
    session_id_json = json.dumps(session_id)
    return_url_json = json.dumps(str(return_url or "").strip())
    port_str = str(NOVNC_PUBLIC_PORT)
    body_class = "mobile-embed" if mobile else ""

    html = """<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8"/>
    <meta name="viewport" content="width=device-width,initial-scale=1,minimum-scale=1,maximum-scale=1,user-scalable=no,viewport-fit=cover"/>
    <title>Stimulir Managed Auth</title>
    <style>
      :root {
        --st-primary: #c9a07a;
        --st-accent: #FFB700;
        --st-ink: #0b1220;
        --st-muted: #6b7280;
        --st-border: rgba(15, 23, 42, 0.10);
        --st-bg: #ffffff;
        --st-soft: rgba(201, 160, 122, 0.10);
      }
      html, body { height: 100%; background: radial-gradient(1200px 600px at 20% 0%, var(--st-soft), transparent 60%), var(--st-bg); color: var(--st-ink); margin: 0; font-family: ui-sans-serif, system-ui, -apple-system, Segoe UI, Roboto, Helvetica, Arial, "Apple Color Emoji", "Segoe UI Emoji"; -webkit-text-size-adjust: 100%; touch-action: manipulation; }
      .wrap { height: 100%; display: flex; flex-direction: column; }
      .top { display:flex; align-items:center; justify-content:space-between; gap: 10px; padding: 14px 18px; border-bottom: 1px solid var(--st-border); backdrop-filter: blur(8px); background: rgba(255,255,255,0.9); }
      .brand { display:flex; gap: 10px; align-items:center; }
      .mark { width: 12px; height: 12px; border-radius: 999px; background: var(--st-accent); box-shadow: 0 0 0 4px rgba(255,183,0,0.15); }
      .title { font-weight: 700; letter-spacing: -0.01em; }
      .sub { font-size: 12px; color: var(--st-muted); }
      .actions { display:flex; gap: 8px; align-items:center; justify-content:flex-end; flex-wrap: wrap; }
      .actions .btn { flex: 0 1 auto; }
      .btn { appearance:none; border:1px solid var(--st-border); background: white; padding: 10px 12px; border-radius: 10px; font-weight: 600; font-size: 13px; line-height: 1.2; min-height: 40px; min-width: 112px; white-space: nowrap; cursor: pointer; }
      .btn.primary { border-color: rgba(201,160,122,0.35); background: linear-gradient(180deg, rgba(201,160,122,0.22), rgba(201,160,122,0.10)); }
      .btn:disabled { opacity: 0.5; cursor: not-allowed; }
      .main { flex: 1; display: grid; grid-template-columns: 390px 1fr; gap: 14px; padding: 14px; }
      .card { border: 1px solid var(--st-border); border-radius: 14px; background: rgba(255,255,255,0.9); overflow: hidden; }
      .card .hd { padding: 12px 12px; border-bottom: 1px solid var(--st-border); }
      .card .bd { padding: 12px 12px; }
      .steps { display:flex; flex-direction: column; gap: 10px; font-size: 13px; color: var(--st-ink); }
      .step { display:flex; gap: 10px; align-items:flex-start; }
      .n { width: 22px; height: 22px; border-radius: 999px; background: rgba(201,160,122,0.18); display:flex; align-items:center; justify-content:center; font-weight: 700; }
      .muted { color: var(--st-muted); font-size: 12px; }
      iframe { width: 100%; height: calc(100vh - 120px); border: 0; background: #0b1220; }
      .status { font-size: 12px; color: var(--st-muted); }
      .field { display:flex; flex-direction: column; gap: 6px; margin-top: 10px; }
      label { font-size: 12px; color: var(--st-muted); }
      input { border: 1px solid var(--st-border); border-radius: 10px; padding: 10px 12px; font-size: 14px; outline: none; }
      input:focus { box-shadow: 0 0 0 4px rgba(201,160,122,0.18); border-color: rgba(201,160,122,0.45); }
      .password-wrap { position: relative; }
      .password-wrap input { width: 100%; padding-right: 42px; box-sizing: border-box; }
      .icon-btn {
        position: absolute;
        right: 8px;
        top: 50%;
        transform: translateY(-50%);
        display: inline-flex;
        align-items: center;
        justify-content: center;
        width: 30px;
        height: 30px;
        border: 0;
        border-radius: 8px;
        background: transparent;
        color: var(--st-muted);
        cursor: pointer;
      }
      .icon-btn:hover { background: rgba(15, 23, 42, 0.06); }
      .icon-btn svg { width: 16px; height: 16px; }
      .row { display:grid; grid-template-columns: repeat(auto-fit, minmax(120px, 1fr)); gap: 8px; align-items:stretch; margin-top: 10px; }
      .row .btn { width: 100%; }
      /* Keep the key auth chips on a single line; allow wrap only on very small screens. */
      .tagrow { display:flex; gap: 8px; align-items: center; flex-wrap: nowrap; margin-top: 8px; overflow: hidden; }
      .pill { display:inline-flex; align-items:center; gap: 6px; padding: 6px 10px; border-radius: 999px; border: 1px solid var(--st-border); font-size: 12px; color: var(--st-muted); background: rgba(255,255,255,0.75); }
      .pill { white-space: nowrap; }
      /* Ensure the 3 chips ("Auth / Blocked / Policy") stay on one row in tight popovers. */
      #tagAuth, #tagBlocked, #tagPolicy { flex: 0 1 auto; overflow: hidden; text-overflow: ellipsis; }
      #tagAuth { max-width: 180px; }
      #tagBlocked { max-width: 220px; }
      #tagPolicy { max-width: 200px; }
      .warn { border-color: rgba(245,158,11,0.35); background: rgba(245,158,11,0.10); color: rgba(146,64,14,1); }
      .ok { border-color: rgba(34,197,94,0.35); background: rgba(34,197,94,0.10); color: rgba(21,128,61,1); }
      .success-box { margin-top: 14px; padding: 16px; border-radius: 12px; border: 1px solid rgba(34,197,94,0.25); background: rgba(34,197,94,0.06); }
      .success-box .success-title { font-weight: 700; font-size: 14px; color: rgba(21,128,61,1); }
      .success-box .success-sub { font-size: 12px; color: var(--st-muted); margin-top: 4px; }
      .remote-hd { display:flex; align-items:center; justify-content:space-between; gap: 8px; }
      .hide { display:none; }
      @media (max-width: 980px) {
        .main { grid-template-columns: 1fr; }
        iframe { height: 65vh; }
      }
      @media (max-width: 980px) {
        .top { flex-direction: column; align-items: stretch; }
        .actions { width: 100%; justify-content: stretch; display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); }
        .actions .btn { width: 100%; }
        .actions .btn.primary { grid-column: auto; }
      }
      @media (max-width: 560px) {
        .wrap { min-height: 100%; }
        .main { padding: 10px; gap: 10px; }
        .card .hd, .card .bd { padding: 10px; }
        .title { font-size: 17px; }
        .sub { font-size: 11px; }
        .pill { font-size: 11px; padding: 5px 8px; }
        .remote-hd { align-items: flex-start; flex-direction: column; }
        .remote-hd #streamStatus { align-self: flex-start; }
      }
      @media (max-width: 480px) {
        .tagrow { flex-wrap: wrap; }
        .row { grid-template-columns: 1fr; }
        .actions { grid-template-columns: 1fr; }
      }
      body.mobile-embed .top {
        position: sticky;
        top: 0;
        z-index: 10;
        padding: 10px 12px;
        justify-content: flex-end;
      }
      body.mobile-embed .brand {
        display: none;
      }
      body.mobile-embed .title {
        font-size: 15px;
      }
      body.mobile-embed .sub {
        display: none;
      }
      body.mobile-embed .main {
        grid-template-columns: 1fr;
        gap: 10px;
        padding: 10px;
      }
      body.mobile-embed .card .hd,
      body.mobile-embed .card .bd {
        padding: 10px;
      }
      body.mobile-embed .actions {
        display: grid;
        grid-template-columns: repeat(2, minmax(0, 1fr));
        width: 100%;
      }
      body.mobile-embed .actions .btn {
        min-width: 0;
        width: 100%;
      }
      body.mobile-embed iframe {
        height: min(60dvh, 640px);
        min-height: 420px;
      }
    </style>
  </head>
  <body class="__BODY_CLASS__">
    <div class="wrap">
      <div class="top">
        <div class="brand">
          <div class="mark"></div>
          <div>
            <div class="title">Stimulir Managed Auth</div>
            <div class="sub">Session-only takeover. Credentials are entered by you, not the agent.</div>
          </div>
        </div>
        <div class="actions">
          <button class="btn" id="btnRefresh">Refresh status</button>
          <button class="btn primary" id="btnDone">Snapshot session</button>
        </div>
      </div>
      <div class="main">
        <div class="card">
          <div class="hd">
            <div style="font-weight:700;">__LOGIN_MODE_TITLE__</div>
            <div class="muted">Provider: __PROVIDER_LABEL__</div>
          </div>
          <div class="bd">
            <div class="tagrow">
              <div class="pill" id="tagAuth">Auth: loading…</div>
              <div class="pill" id="tagBlocked">Blocked: -</div>
              <div class="pill" id="tagPolicy" title="Auth policy: __POLICY_MODE_LABEL__">Policy: session_only</div>
            </div>
            <div style="margin-top: 6px;" class="status" id="status"></div>
            <div id="manualHint" class="muted hide" style="margin-top: 8px;">__MANUAL_HINT__</div>

            <div id="successBox" class="success-box hide">
              <div class="success-title">Signed in to __PROVIDER_LABEL__</div>
              <div class="success-sub">Session is authenticated. Click <strong>Snapshot session</strong> above to save cookies and return to automation.</div>
            </div>

            <div id="loginForm">
              <div id="credentialControls">
                <div class="field">
                  <label for="email">Email</label>
                  <input id="email" type="email" autocomplete="username" placeholder="you@company.com"/>
                </div>
                <div class="field">
                  <label for="password">Password</label>
                  <div class="password-wrap">
                    <input id="password" type="password" autocomplete="current-password" placeholder="••••••••"/>
                    <button class="icon-btn" id="btnTogglePassword" type="button" aria-label="Show password" title="Show password" aria-pressed="false">
                      <svg id="iconEyeOpen" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                        <path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7-10-7-10-7z"></path>
                        <circle cx="12" cy="12" r="3"></circle>
                      </svg>
                      <svg id="iconEyeOff" class="hide" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                        <path d="m3 3 18 18"></path>
                        <path d="M10.6 10.7a3 3 0 0 0 4.2 4.2"></path>
                        <path d="M9.4 5.1A10.7 10.7 0 0 1 12 5c6.5 0 10 7 10 7a17.7 17.7 0 0 1-2.3 3.2"></path>
                        <path d="M6.6 6.7C4.1 8.3 2.5 12 2.5 12S6 19 12 19c1.7 0 3.2-.4 4.5-1.1"></path>
                      </svg>
                    </button>
                  </div>
                </div>
                <div class="row">
                  <button class="btn primary" id="btnAssistLogin">Sign in</button>
                  <button class="btn hide" id="btnFillOnly">Fill in browser (no submit)</button>
                </div>
              </div>
              <div class="row">
                <button class="btn" id="btnKeyboard">Keyboard test</button>
                <button class="btn" id="btnBack">Back to __PROVIDER_LABEL__</button>
              </div>

              <div id="mfaBox" class="hide" style="margin-top: 12px;">
                <div class="pill warn" id="mfaHint">MFA required</div>
                <div class="field">
                  <label for="mfaCode">Verification code</label>
                  <input id="mfaCode" type="text" inputmode="numeric" autocomplete="one-time-code" placeholder="123456"/>
                </div>
                <div class="row">
                  <button class="btn primary" id="btnAssistMfa">Submit code</button>
                  <button class="btn" id="btnMfaRefresh">I approved push, recheck</button>
                </div>
                <div class="muted" style="margin-top: 8px;">If assisted fill doesn't match what you see, use the remote browser.</div>
              </div>
            </div>
          </div>
        </div>

        <div class="card">
          <div class="hd remote-hd">
            <div>
              <div style="font-weight:700;">Remote browser</div>
              <div class="muted">If the view is blank, wait 5–10 seconds and refresh status.</div>
            </div>
            <div class="pill" id="streamStatus">Stream: checking…</div>
          </div>
          <iframe id="vncFrame"></iframe>
        </div>
      </div>
    </div>

    <script>
      const sessionId = __SESSION_ID_JSON__;
      const returnUrl = __RETURN_URL_JSON__;
      const NOVNC_PORT = __NOVNC_PORT__;
      const vnc = document.getElementById('vncFrame');
      const statusEl = document.getElementById('status');
      const tagAuthEl = document.getElementById('tagAuth');
      const tagBlockedEl = document.getElementById('tagBlocked');
      const streamStatusEl = document.getElementById('streamStatus');
      const passwordInputEl = document.getElementById('password');
      const togglePasswordBtnEl = document.getElementById('btnTogglePassword');
      const eyeOpenIconEl = document.getElementById('iconEyeOpen');
      const eyeOffIconEl = document.getElementById('iconEyeOff');
      const baseHost = window.location.hostname;
      const mfaBox = document.getElementById('mfaBox');
      const mfaHint = document.getElementById('mfaHint');
      const credentialControls = document.getElementById('credentialControls');
      const manualHintEl = document.getElementById('manualHint');
      const assistLoginBtn = document.getElementById('btnAssistLogin');
      const fillOnlyBtn = document.getElementById('btnFillOnly');
      const assistedDisabled = __ASSISTED_DISABLED__;
      const loginForm = document.getElementById('loginForm');
      const successBox = document.getElementById('successBox');
      let statusTimer = null;
      let streamTimer = null;
      let autoTriedProviderLogin = false;
      let autoOpenedProviderLogin = false;
      let autoOpeningProviderLogin = false;

      function stopPolling() {
        if (statusTimer) {
          clearInterval(statusTimer);
          statusTimer = null;
        }
        if (streamTimer) {
          clearInterval(streamTimer);
          streamTimer = null;
        }
      }

      function setPasswordVisible(visible) {
        if (!passwordInputEl || !togglePasswordBtnEl) return;
        passwordInputEl.type = visible ? 'text' : 'password';
        togglePasswordBtnEl.setAttribute('aria-pressed', visible ? 'true' : 'false');
        togglePasswordBtnEl.setAttribute('aria-label', visible ? 'Hide password' : 'Show password');
        togglePasswordBtnEl.setAttribute('title', visible ? 'Hide password' : 'Show password');
        if (eyeOpenIconEl) eyeOpenIconEl.classList.toggle('hide', visible);
        if (eyeOffIconEl) eyeOffIconEl.classList.toggle('hide', !visible);
      }

      function setAuthTags(authenticated, blockedReason) {
        if (tagAuthEl) {
          tagAuthEl.textContent = authenticated ? 'Auth: authenticated' : 'Auth: unauthenticated';
          tagAuthEl.classList.toggle('ok', authenticated);
        }
        if (tagBlockedEl) {
          const reason = (blockedReason || '').trim();
          tagBlockedEl.textContent = reason ? `Blocked: ${reason}` : 'Blocked: -';
          tagBlockedEl.classList.toggle('warn', !!reason);
        }
        // Toggle login form vs success state
        if (authenticated) {
          if (loginForm) loginForm.classList.add('hide');
          if (successBox) successBox.classList.remove('hide');
          if (manualHintEl) manualHintEl.classList.add('hide');
        } else {
          if (loginForm) loginForm.classList.remove('hide');
          if (successBox) successBox.classList.add('hide');
          if (assistedDisabled) {
            if (credentialControls) credentialControls.classList.remove('hide');
            if (assistLoginBtn) assistLoginBtn.classList.add('hide');
            if (fillOnlyBtn) fillOnlyBtn.classList.remove('hide');
            if (mfaBox) mfaBox.classList.add('hide');
            if (manualHintEl) manualHintEl.classList.remove('hide');
          } else if (manualHintEl) {
            if (assistLoginBtn) assistLoginBtn.classList.remove('hide');
            if (fillOnlyBtn) fillOnlyBtn.classList.add('hide');
            manualHintEl.classList.add('hide');
          }
        }
      }

      function ensureRemoteOpen() {
        if (vnc.src) return;
        const proto = window.location.protocol === 'https:' ? 'https:' : 'http:';
        vnc.src = `${proto}//${baseHost}:${NOVNC_PORT}/vnc.html?autoconnect=true&reconnect=true&resize=remote&path=websockify&host=${baseHost}&port=${NOVNC_PORT}`;
      }

      async function refreshStatus() {
        try {
          const resp = await fetch(`/sessions/${sessionId}/status`, { headers: { 'accept': 'application/json' } });
          if (!resp.ok) {
            if (resp.status === 404 || resp.status === 410) {
              stopPolling();
              setAuthTags(false, 'session_closed');
              statusEl.textContent = 'Session ended. Close this view and start takeover again.';
              return;
            }
            statusEl.textContent = `Status: error (${resp.status})`;
            return;
          }
          const data = await resp.json();
          if (data.authenticated) {
            setAuthTags(true, null);
            statusEl.textContent = '';
            mfaBox.classList.add('hide');
            if (fillOnlyBtn) fillOnlyBtn.disabled = false;
            if (assistLoginBtn) assistLoginBtn.disabled = false;
          } else {
            setAuthTags(false, data.blocked_reason || null);
            if (data.blocked_reason === 'waf_block') {
              statusEl.textContent =
                '__PROVIDER_LABEL__ blocked this cloud browser (WAF). Credentials will not work in this session.';
              if (fillOnlyBtn) fillOnlyBtn.disabled = true;
              if (assistLoginBtn) assistLoginBtn.disabled = true;
            } else {
              statusEl.textContent = '';
              if (fillOnlyBtn) fillOnlyBtn.disabled = false;
              if (assistLoginBtn) assistLoginBtn.disabled = false;
            }
            if (assistedDisabled && !autoTriedProviderLogin && !autoOpenedProviderLogin) {
              const finalUrl = String(data.final_url || '').toLowerCase();
              const shouldPrimeLogin =
                !finalUrl ||
                finalUrl.includes('go.xero.com') ||
                data.blocked_reason === 'login_wall' ||
                data.blocked_reason === 'invalid_credentials';
              if (shouldPrimeLogin) {
                primeProviderLogin();
              }
            }
            if (!assistedDisabled && data.blocked_reason === 'mfa_required') {
              mfaBox.classList.remove('hide');
              ensureRemoteOpen();
            }
          }
        } catch (e) {
          statusEl.textContent = 'Status: error (' + String(e) + ')';
        }
      }

      async function fillCredentialsNoSubmit() {
        const email = (document.getElementById('email').value || '').trim();
        const password = (document.getElementById('password').value || '');
        if (!email || !password) {
          statusEl.textContent = 'Enter email and password first.';
          return;
        }
        statusEl.textContent = 'Filling login form in remote browser...';
        try {
          const resp = await fetch(`/sessions/${sessionId}/debug/fill-credentials`, {
            method: 'POST',
            headers: { 'content-type': 'application/json' },
            body: JSON.stringify({ email, password })
          });
          const data = await resp.json();
          if (!resp.ok) {
            statusEl.textContent = `Fill failed: ${data?.detail || resp.status}`;
            ensureRemoteOpen();
            return;
          }
          ensureRemoteOpen();
          statusEl.textContent = 'Filled. Click Sign in in the remote browser.';
        } catch (e) {
          statusEl.textContent = 'Fill failed: ' + String(e);
          ensureRemoteOpen();
        } finally {
          document.getElementById('password').value = '';
          setPasswordVisible(false);
        }
      }

      async function keyboardTest() {
        try {
          const resp = await fetch(`/sessions/${sessionId}/debug/keyboard-test`, { method: 'POST' });
          if (!resp.ok) {
            statusEl.textContent = `Keyboard test failed (${resp.status})`;
            return;
          }
          ensureRemoteOpen();
          statusEl.textContent = 'Keyboard test opened in remote browser.';
        } catch (e) {
          statusEl.textContent = 'Keyboard test failed: ' + String(e);
        }
      }

      async function primeProviderLogin() {
        if (!assistedDisabled || autoTriedProviderLogin || autoOpenedProviderLogin || autoOpeningProviderLogin) return;
        autoOpeningProviderLogin = true;
        autoTriedProviderLogin = true;
        try {
          ensureRemoteOpen();
          const resp = await fetch(`/sessions/${sessionId}/debug/open-provider-login`, { method: 'POST' });
          if (resp.ok) {
            autoOpenedProviderLogin = true;
            statusEl.textContent = 'Opened __PROVIDER_LABEL__ login in remote browser.';
          } else {
            statusEl.textContent = `Auto-open __PROVIDER_LABEL__ login failed (${resp.status}).`;
          }
        } catch (_e) {
          // Keep manual Back button available; avoid noisy retries.
        } finally {
          autoOpeningProviderLogin = false;
        }
      }

      async function backToProvider() {
        try {
          const resp = await fetch(`/sessions/${sessionId}/debug/open-provider-login`, { method: 'POST' });
          if (!resp.ok) {
            statusEl.textContent = `Back to __PROVIDER_LABEL__ failed (${resp.status})`;
            return;
          }
          ensureRemoteOpen();
          statusEl.textContent = 'Opened __PROVIDER_LABEL__ login in remote browser.';
        } catch (e) {
          statusEl.textContent = 'Back to __PROVIDER_LABEL__ failed: ' + String(e);
        }
      }

      async function assistedLogin() {
        if (assistedDisabled) {
          statusEl.textContent = 'Assisted sign-in is disabled for __PROVIDER_LABEL__. Use remote browser + Keyboard test.';
          ensureRemoteOpen();
          return;
        }
        const email = (document.getElementById('email').value || '').trim();
        const password = (document.getElementById('password').value || '');
        if (!email || !password) {
          statusEl.textContent = 'Enter email and password first.';
          return;
        }
        statusEl.textContent = 'Signing in…';
        try {
          const resp = await fetch(`/sessions/${sessionId}/assisted-login`, {
            method: 'POST',
            headers: { 'content-type': 'application/json' },
            body: JSON.stringify({ email, password })
          });
          const data = await resp.json();
          if (!resp.ok) {
            if (resp.status === 404 || resp.status === 410) {
              stopPolling();
              statusEl.textContent = 'Session ended. Close this view and start takeover again.';
              return;
            }
            statusEl.textContent = `Sign-in failed: ${data?.detail || resp.status}`;
            return;
          }
          if (data.authenticated) {
            setAuthTags(true, null);
            statusEl.textContent = 'Signed in. Click “Snapshot session”.';
            mfaBox.classList.add('hide');
          } else {
            const reason = data.blocked_reason || 'unknown';
            setAuthTags(false, reason);
            statusEl.textContent = 'Not authenticated yet.';
            if (reason === 'mfa_required') {
              mfaBox.classList.remove('hide');
              mfaHint.textContent = data.mfa_hint ? `MFA required: ${data.mfa_hint}` : 'MFA required';
              ensureRemoteOpen();
            } else if (reason === 'invalid_credentials') {
              mfaBox.classList.add('hide');
              statusEl.textContent = '__PROVIDER_LABEL__ rejected credentials. Try remote browser + clipboard.';
              ensureRemoteOpen();
            } else {
              mfaBox.classList.add('hide');
            }
          }
        } catch (e) {
          statusEl.textContent = 'Sign-in failed: ' + String(e);
        } finally {
          document.getElementById('password').value = '';
          setPasswordVisible(false);
        }
      }

      async function assistedMfa() {
        if (assistedDisabled) {
          statusEl.textContent = 'Manual MFA only in remote browser for __PROVIDER_LABEL__.';
          ensureRemoteOpen();
          return;
        }
        const code = (document.getElementById('mfaCode').value || '').trim();
        if (!code) {
          statusEl.textContent = 'Enter the verification code first.';
          return;
        }
        statusEl.textContent = 'Submitting code…';
        try {
          const resp = await fetch(`/sessions/${sessionId}/assisted-mfa`, {
            method: 'POST',
            headers: { 'content-type': 'application/json' },
            body: JSON.stringify({ code })
          });
          const data = await resp.json();
          if (!resp.ok) {
            if (resp.status === 404 || resp.status === 410) {
              stopPolling();
              statusEl.textContent = 'Session ended. Close this view and start takeover again.';
              return;
            }
            statusEl.textContent = `MFA submit failed: ${data?.detail || resp.status}`;
            ensureRemoteOpen();
            return;
          }
          if (data.authenticated) {
            setAuthTags(true, null);
            statusEl.textContent = 'MFA complete. Click “Snapshot session”.';
            mfaBox.classList.add('hide');
          } else {
            setAuthTags(false, data.blocked_reason || 'unknown');
            statusEl.textContent = `Still not authenticated (reason=${data.blocked_reason || 'unknown'}).`;
            ensureRemoteOpen();
          }
        } catch (e) {
          statusEl.textContent = 'MFA submit failed: ' + String(e);
          ensureRemoteOpen();
        } finally {
          document.getElementById('mfaCode').value = '';
        }
      }

      function refreshStreamStatus() {
        const wsProto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
        const wsUrl = `${wsProto}//${baseHost}:${NOVNC_PORT}/websockify`;
        try {
          const ws = new WebSocket(wsUrl);
          const startedAt = Date.now();
          ws.onopen = () => {
            ws.close();
            const dt = Date.now() - startedAt;
            if (streamStatusEl) streamStatusEl.textContent = 'Stream: ok (' + String(dt) + 'ms)';
          };
          ws.onerror = () => {
            if (streamStatusEl) streamStatusEl.textContent = 'Stream: down';
          };
        } catch (_e) {
          if (streamStatusEl) streamStatusEl.textContent = 'Stream: down';
        }
      }

	      function isEmbedded() {
	        try { return new URLSearchParams(window.location.search).get('embed') === '1'; } catch (_e) { return false; }
	      }

	      async function complete() {
	        // Embedded mode: close immediately and let backend snapshot during "Resume Automation".
	        // This avoids closing the managed-auth session too early.
	        if (isEmbedded() && window.parent) {
	          stopPolling();
	          statusEl.textContent = 'Returning to task…';
	          window.parent.postMessage({ type: 'stimulir_managed_auth', action: 'snapshot_complete', session_id: sessionId }, '*');
	          return;
	        }

	        // Standalone mode fallback: keep explicit snapshot behavior.
	        try {
	          statusEl.textContent = 'Completing…';
	          const resp = await fetch(`/sessions/${sessionId}/complete`, { method: 'POST' });
	          const data = await resp.json();
	          if (!resp.ok) {
	            statusEl.textContent = `Complete failed: ${data?.detail || resp.status}`;
	            return;
	          }
          if (data.authenticated) {
            setAuthTags(true, null);
            stopPolling();
            if (returnUrl) {
              statusEl.textContent = 'Saved session. Returning to Stimulir…';
              window.location.assign(returnUrl);
              return;
            }
            statusEl.textContent = 'Saved session. Return to Stimulir and click “Resume Automation”.';
          } else {
            setAuthTags(false, data.blocked_reason || 'unknown');
            statusEl.textContent = 'Still unauthenticated. Use remote browser if needed.';
          }
	        } catch (e) {
	          statusEl.textContent = 'Complete failed: ' + String(e);
	        }
	      }

      document.getElementById('btnRefresh').addEventListener('click', refreshStatus);
      document.getElementById('btnDone').addEventListener('click', complete);
      document.getElementById('btnKeyboard').addEventListener('click', keyboardTest);
      document.getElementById('btnBack').addEventListener('click', backToProvider);
      document.getElementById('btnAssistLogin').addEventListener('click', assistedLogin);
      document.getElementById('btnFillOnly').addEventListener('click', fillCredentialsNoSubmit);
      document.getElementById('btnAssistMfa').addEventListener('click', assistedMfa);
      document.getElementById('btnMfaRefresh').addEventListener('click', refreshStatus);
      if (togglePasswordBtnEl) {
        togglePasswordBtnEl.addEventListener('click', () => {
          const visible = passwordInputEl && passwordInputEl.type === 'text';
          setPasswordVisible(!visible);
        });
      }

      if (assistedDisabled) {
        if (credentialControls) credentialControls.classList.remove('hide');
        if (assistLoginBtn) assistLoginBtn.classList.add('hide');
        if (fillOnlyBtn) fillOnlyBtn.classList.remove('hide');
        if (mfaBox) mfaBox.classList.add('hide');
        if (manualHintEl) manualHintEl.classList.remove('hide');
      }
      setPasswordVisible(false);
      ensureRemoteOpen();
      refreshStatus();
      refreshStreamStatus();
      statusTimer = setInterval(refreshStatus, 5000);
      streamTimer = setInterval(refreshStreamStatus, 5000);
    </script>
  </body>
</html>"""

    return (
        html.replace("__SESSION_ID_JSON__", session_id_json)
        .replace("__RETURN_URL_JSON__", return_url_json)
        .replace("__NOVNC_PORT__", port_str)
        .replace("__PROVIDER_LABEL__", provider_label)
        .replace("__LOGIN_MODE_TITLE__", login_mode_title)
        .replace("__POLICY_MODE_LABEL__", policy_mode_label)
        .replace("__MANUAL_HINT__", manual_hint)
        .replace("__ASSISTED_DISABLED__", "true" if assisted_disabled else "false")
        .replace("__BODY_CLASS__", body_class)
    )


def _render_takeover_page_google(
    session_id: str, return_url: Optional[str] = None, mobile: bool = False
) -> str:
    """Minimal provider-specific takeover UI for Google sessions."""
    session_id_json = json.dumps(session_id)
    return_url_json = json.dumps(str(return_url or "").strip())
    port_str = str(NOVNC_PUBLIC_PORT)
    body_class = "mobile-embed" if mobile else ""

    html = """<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8"/>
    <meta name="viewport" content="width=device-width,initial-scale=1,minimum-scale=1,maximum-scale=1,user-scalable=no,viewport-fit=cover"/>
    <title>Stimulir Managed Auth</title>
    <style>
      html, body { height: 100%; margin: 0; font-family: ui-sans-serif, system-ui, -apple-system, Segoe UI, Roboto, Helvetica, Arial; background: #fff; color: #0b1220; -webkit-text-size-adjust: 100%; touch-action: manipulation; }
      .wrap { display: flex; flex-direction: column; height: 100%; }
      .top { display:flex; align-items:center; justify-content:space-between; gap: 10px; padding: 12px 14px; border-bottom: 1px solid rgba(15,23,42,0.12); background: rgba(255,255,255,0.95); }
      .title { font-weight: 700; }
      .sub { font-size: 12px; color: #6b7280; }
      .actions { display:flex; gap: 8px; flex-wrap: wrap; }
      .btn { border: 1px solid rgba(15,23,42,0.14); background: #fff; border-radius: 10px; padding: 9px 12px; cursor: pointer; font-weight: 600; }
      .btn.primary { border-color: rgba(201,160,122,0.45); background: rgba(201,160,122,0.14); }
      .main { flex: 1; display: flex; flex-direction: column; gap: 10px; padding: 10px; min-height: 0; }
      .card { border: 1px solid rgba(15,23,42,0.12); border-radius: 12px; overflow: hidden; background: #fff; }
      .card .hd { padding: 10px 12px; border-bottom: 1px solid rgba(15,23,42,0.10); font-weight: 700; }
      .card .bd { padding: 12px; font-size: 13px; color: #111827; }
      .guide .hd { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
      .guide-toggle { padding: 6px 10px; border-radius: 8px; font-size: 12px; }
      .guide-status { padding: 10px 12px; border-top: 1px solid rgba(15,23,42,0.10); background: rgba(15,23,42,0.02); }
      .guide.collapsed .bd { display: none; }
      .guide.collapsed .guide-status { border-top: 0; }
      .remote { flex: 1; display: flex; flex-direction: column; min-height: 0; }
      .status { font-size: 12px; color: #6b7280; }
      .guide-status .status + .status { margin-top: 4px; }
      iframe { width: 100%; flex: 1; min-height: 420px; border: 0; background: #0b1220; }
      @media (max-width: 980px) {
        iframe { min-height: 58vh; }
      }
      body.mobile-embed .top {
        position: sticky;
        top: 0;
        z-index: 10;
        padding: 10px 12px;
        justify-content: flex-end;
      }
      body.mobile-embed .brand-copy {
        display: none;
      }
      body.mobile-embed .sub {
        display: none;
      }
      body.mobile-embed .main {
        padding: 8px;
        gap: 8px;
      }
      body.mobile-embed .actions {
        width: 100%;
        display: grid;
        grid-template-columns: repeat(2, minmax(0, 1fr));
      }
      body.mobile-embed .actions .btn {
        width: 100%;
      }
      body.mobile-embed iframe {
        min-height: 60vh;
      }
    </style>
  </head>
  <body class="__BODY_CLASS__">
    <div class="wrap">
      <div class="top">
        <div class="brand-copy">
          <div class="title">Stimulir Managed Auth</div>
          <div class="sub">Provider: Google</div>
        </div>
        <div class="actions">
          <button class="btn" id="btnRefresh">Refresh status</button>
          <button class="btn primary" id="btnDone">Snapshot session</button>
        </div>
      </div>
      <div class="main">
        <div class="card guide collapsed" id="guideCard">
          <div class="hd">
            <span>Manual Google login (recommended)</span>
            <button class="btn guide-toggle" id="btnGuideToggle" type="button" aria-expanded="false">Show steps</button>
          </div>
          <div class="bd" id="guideBody">
            1. Sign in to your Google account in the remote browser.<br/>
            2. Open Gmail/Calendar to confirm the authenticated session.<br/>
            3. Click <strong>Snapshot session</strong>.<br/>
            4. Return to Stimulir and click <strong>Resume Automation</strong>.
          </div>
          <div class="guide-status">
            <div class="status">Assisted credential fill is disabled for Google to reduce anti-bot challenges.</div>
            <div class="status" id="status">Status: loading…</div>
          </div>
        </div>
        <div class="card remote">
          <div class="hd">Remote browser</div>
          <iframe id="vncFrame"></iframe>
        </div>
      </div>
    </div>
    <script>
      const sessionId = __SESSION_ID_JSON__;
      const returnUrl = __RETURN_URL_JSON__;
      const NOVNC_PORT = __NOVNC_PORT__;
      const statusEl = document.getElementById('status');
      const vnc = document.getElementById('vncFrame');
      const guideCard = document.getElementById('guideCard');
      const guideToggleBtn = document.getElementById('btnGuideToggle');
      const baseHost = window.location.hostname;
      let statusTimer = null;

      function setGuideCollapsed(collapsed) {
        if (!guideCard || !guideToggleBtn) return;
        guideCard.classList.toggle('collapsed', collapsed);
        guideToggleBtn.textContent = collapsed ? 'Show steps' : 'Hide steps';
        guideToggleBtn.setAttribute('aria-expanded', collapsed ? 'false' : 'true');
      }

      function stopPolling() {
        if (statusTimer) {
          clearInterval(statusTimer);
          statusTimer = null;
        }
      }

      function ensureRemoteOpen() {
        if (vnc.src) return;
        const proto = window.location.protocol === 'https:' ? 'https:' : 'http:';
        vnc.src = `${proto}//${baseHost}:${NOVNC_PORT}/vnc.html?autoconnect=true&reconnect=true&resize=remote&path=websockify&host=${baseHost}&port=${NOVNC_PORT}`;
      }

      async function refreshStatus() {
        try {
          const resp = await fetch(`/sessions/${sessionId}/status`, { headers: { 'accept': 'application/json' } });
          if (!resp.ok) {
            if (resp.status === 404 || resp.status === 410) {
              stopPolling();
              statusEl.textContent = 'Status: session ended. Close this view and start takeover again.';
              return;
            }
            statusEl.textContent = `Status: error (${resp.status})`;
            return;
          }
          const data = await resp.json();
          if (data.authenticated) {
            statusEl.textContent = 'Status: authenticated';
          } else {
            statusEl.textContent = data.blocked_reason
              ? `Status: unauthenticated (${data.blocked_reason})`
              : 'Status: unauthenticated';
          }
        } catch (e) {
          statusEl.textContent = 'Status: error (' + String(e) + ')';
        }
      }

      async function complete() {
        // Embedded mode: close immediately and let backend snapshot during "Resume Automation".
        try {
          if (new URLSearchParams(window.location.search).get('embed') === '1' && window.parent) {
            stopPolling();
            statusEl.textContent = 'Returning to task…';
            window.parent.postMessage({ type: 'stimulir_managed_auth', action: 'snapshot_complete', session_id: sessionId }, '*');
            return;
          }
        } catch (_e) {}

        // Standalone mode fallback.
        try {
          statusEl.textContent = 'Completing…';
          const resp = await fetch(`/sessions/${sessionId}/complete`, { method: 'POST' });
          const data = await resp.json();
          if (!resp.ok) {
            if (resp.status === 404 || resp.status === 410) {
              stopPolling();
              statusEl.textContent = 'Session ended. Close this view and start takeover again.';
              return;
            }
            statusEl.textContent = `Complete failed: ${data?.detail || resp.status}`;
            return;
          }
          if (data.authenticated) {
            stopPolling();
            if (returnUrl) {
              statusEl.textContent = 'Saved session. Returning to Stimulir…';
              window.location.assign(returnUrl);
              return;
            }
            statusEl.textContent = 'Completed: authenticated. Return to Stimulir and click Resume Automation.';
          } else {
            statusEl.textContent = `Completed: still unauthenticated (${data.blocked_reason || 'unknown'}).`;
          }
        } catch (e) {
          statusEl.textContent = 'Complete failed: ' + String(e);
        }
      }

      document.getElementById('btnRefresh').addEventListener('click', refreshStatus);
      document.getElementById('btnDone').addEventListener('click', complete);
      if (guideToggleBtn && guideCard) {
        guideToggleBtn.addEventListener('click', () => {
          const collapsed = guideCard.classList.contains('collapsed');
          setGuideCollapsed(!collapsed);
        });
      }
      setGuideCollapsed(true);
      ensureRemoteOpen();
      refreshStatus();
      statusTimer = setInterval(refreshStatus, 5000);
    </script>
  </body>
</html>"""
    return (
        html.replace("__SESSION_ID_JSON__", session_id_json)
        .replace("__RETURN_URL_JSON__", return_url_json)
        .replace("__NOVNC_PORT__", port_str)
        .replace("__BODY_CLASS__", body_class)
    )


@app.get("/debug/novnc")
async def debug_novnc() -> JSONResponse:
    """Return useful runtime diagnostics for debugging blank/reset noVNC views."""
    def _tail(path: str, limit: int = 2000) -> str:
        try:
            with open(path, "r", encoding="utf-8", errors="ignore") as f:
                data = f.read()
            return data[-limit:]
        except Exception as exc:
            return f"<unavailable: {exc}>"

    # Best-effort process liveness; this is a container-local view.
    proc_out = ""
    try:
        import subprocess
        proc_out = subprocess.check_output(["ps", "aux"], text=True)[-4000:]
    except Exception as exc:
        proc_out = f"<unavailable: {exc}>"

    return JSONResponse(
        {
            "time": _utcnow().isoformat(),
            "x11vnc_log_tail": _tail("/tmp/x11vnc.log"),
            "websockify_log_tail": _tail("/tmp/websockify.log"),
            "openbox_log_tail": _tail("/tmp/openbox.log"),
            "ps_aux_tail": proc_out,
        }
    )


@app.get("/sessions/{session_id}", response_class=HTMLResponse)
async def session_view(session_id: str, request: Request) -> str:
    sess = _sessions.get(session_id)
    if not sess:
        raise HTTPException(status_code=404, detail="session not found")
    await _ensure_not_expired(sess)
    return_url = str(request.query_params.get("return_url") or "").strip() or None
    mobile = str(request.query_params.get("mobile") or "").strip() == "1"
    if sess.provider == "google":
        return _render_takeover_page_google(session_id, return_url=return_url, mobile=mobile)
    return _render_takeover_page_v2(session_id, sess.provider, return_url=return_url, mobile=mobile)


class AssistedLoginRequest(BaseModel):
    email: str
    password: str


class AssistedLoginResponse(BaseModel):
    authenticated: bool
    final_url: Optional[str] = None
    blocked_reason: Optional[str] = None
    mfa_hint: Optional[str] = None


@app.post("/sessions/{session_id}/assisted-login", response_model=AssistedLoginResponse)
async def assisted_login(session_id: str, req: AssistedLoginRequest) -> AssistedLoginResponse:
    """Fill provider login form via Playwright (no remote typing required).

    Session-only policy still holds: credentials are never stored in this service.
    """
    sess = _sessions.get(session_id)
    if not sess:
        raise HTTPException(status_code=404, detail="session not found")
    await _ensure_not_expired(sess)

    if sess.provider == "xero":
        if not XERO_ASSISTED_FILL_ENABLED:
            raise HTTPException(
                status_code=409,
                detail="xero assisted-login disabled; use remote browser + keyboard test",
            )
        # Force to login page for deterministic selectors.
        login_url = _provider_login_url("xero")
        try:
            await sess.page.goto(login_url, wait_until="domcontentloaded")
        except TypeError:
            await sess.page.goto(login_url)

        email_loc = sess.page.locator("input[type='email'], input[name*='email' i], input#email").first
        pass_loc = sess.page.locator("input[type='password'], input[name*='password' i]").first

        try:
            await email_loc.wait_for(state="visible", timeout=10_000)
            await email_loc.fill(req.email)
        except Exception:
            try:
                await sess.page.get_by_label(re.compile("email", re.I)).fill(req.email)
            except Exception as exc:
                raise HTTPException(status_code=500, detail=f"unable to locate email input: {exc}")

        try:
            await pass_loc.wait_for(state="visible", timeout=10_000)
            await pass_loc.fill(req.password)
        except Exception:
            try:
                await sess.page.get_by_label(re.compile("password", re.I)).fill(req.password)
            except Exception as exc:
                raise HTTPException(status_code=500, detail=f"unable to locate password input: {exc}")

        # Submit.
        try:
            await sess.page.get_by_role("button", name=re.compile(r"(log in|sign in)", re.I)).first.click()
        except Exception:
            try:
                await sess.page.locator("button[type='submit']").first.click()
            except Exception as exc:
                raise HTTPException(status_code=500, detail=f"unable to submit login form: {exc}")

        # Let navigation settle.
        try:
            await sess.page.wait_for_load_state("domcontentloaded", timeout=15_000)
        except Exception:
            pass
        await asyncio.sleep(1.0)

        final_url, page_html, blocked, authenticated = await _xero_auth_snapshot(sess)
        mfa_hint = await _xero_extract_mfa_hint(sess) if blocked == "mfa_required" else None
        return AssistedLoginResponse(
            authenticated=authenticated,
            final_url=final_url,
            blocked_reason=blocked,
            mfa_hint=mfa_hint,
        )

    if sess.provider == "google":
        login_url = _provider_login_url("google")
        try:
            await sess.page.goto(login_url, wait_until="domcontentloaded")
        except TypeError:
            await sess.page.goto(login_url)

        await asyncio.sleep(0.5)

        # Account chooser can hide the email input. Prefer a deterministic "use another account" click.
        try:
            await sess.page.get_by_text(re.compile("use another account", re.I)).first.click(timeout=3_000)
        except Exception:
            pass

        target_email = (req.email or "").strip().lower()

        pass_loc = sess.page.locator("input[type='password'], input[name='Passwd'], input[name*='password' i]").first
        password_ready = False
        try:
            await pass_loc.wait_for(state="visible", timeout=2_000)
            password_ready = True
        except Exception:
            password_ready = False

        # If Google has pre-selected a different account, entering the right password for
        # the wrong account looks exactly like "invalid credentials". Force identifier flow.
        if password_ready and target_email:
            page_text = ""
            try:
                page_text = (await sess.page.inner_text("body") or "").lower()
            except Exception:
                page_text = ""
            if target_email not in page_text:
                switched_to_identifier = False
                try:
                    await sess.page.get_by_text(re.compile(r"(use another account|not you\\?)", re.I)).first.click(timeout=4_000)
                    switched_to_identifier = True
                except Exception:
                    switched_to_identifier = False

                if switched_to_identifier:
                    password_ready = False
                else:
                    raise HTTPException(
                        status_code=400,
                        detail=(
                            "Google account chooser appears to be on a different account. "
                            "Use 'Back to Google' in remote browser and choose 'Use another account', then retry."
                        ),
                    )

        if not password_ready:
            email_loc = sess.page.locator("input[type='email'], input[name='identifier'], input#identifierId").first
            try:
                await email_loc.wait_for(state="visible", timeout=12_000)
                await email_loc.fill(req.email)
            except Exception:
                try:
                    await sess.page.get_by_label(re.compile("email", re.I)).fill(req.email)
                except Exception as exc:
                    raise HTTPException(status_code=500, detail=f"unable to locate google email input: {exc}")

            submitted_identifier = False
            for selector in ["#identifierNext button", "#identifierNext div[role='button']"]:
                try:
                    await sess.page.locator(selector).first.click(timeout=5_000)
                    submitted_identifier = True
                    break
                except Exception:
                    continue
            if not submitted_identifier:
                try:
                    await sess.page.get_by_role("button", name=re.compile(r"(next|continue)", re.I)).first.click(timeout=5_000)
                    submitted_identifier = True
                except Exception:
                    submitted_identifier = False
            if not submitted_identifier:
                try:
                    await sess.page.keyboard.press("Enter")
                    submitted_identifier = True
                except Exception:
                    pass
            if not submitted_identifier:
                raise HTTPException(status_code=500, detail="unable to submit google identifier step")

            try:
                await pass_loc.wait_for(state="visible", timeout=18_000)
                password_ready = True
            except Exception:
                password_ready = False

        if not password_ready:
            raise HTTPException(status_code=500, detail="google password input not available yet")

        try:
            await pass_loc.fill(req.password)
        except Exception:
            try:
                await sess.page.get_by_label(re.compile("password", re.I)).fill(req.password)
            except Exception as exc:
                raise HTTPException(status_code=500, detail=f"unable to fill google password input: {exc}")

        submitted_password = False
        for selector in ["#passwordNext button", "#passwordNext div[role='button']"]:
            try:
                await sess.page.locator(selector).first.click(timeout=5_000)
                submitted_password = True
                break
            except Exception:
                continue
        if not submitted_password:
            try:
                await sess.page.get_by_role("button", name=re.compile(r"(next|sign in|continue)", re.I)).first.click(timeout=5_000)
                submitted_password = True
            except Exception:
                submitted_password = False
        if not submitted_password:
            try:
                await sess.page.keyboard.press("Enter")
                submitted_password = True
            except Exception:
                pass
        if not submitted_password:
            raise HTTPException(status_code=500, detail="unable to submit google password step")

        try:
            await sess.page.wait_for_load_state("domcontentloaded", timeout=18_000)
        except Exception:
            pass
        await asyncio.sleep(1.0)

        final_url, page_html, blocked, authenticated = await _google_auth_snapshot(sess)
        mfa_hint = await _google_extract_mfa_hint(sess) if blocked == "mfa_required" else None
        return AssistedLoginResponse(
            authenticated=authenticated,
            final_url=final_url,
            blocked_reason=blocked,
            mfa_hint=mfa_hint,
        )

    raise HTTPException(status_code=400, detail="assisted-login is only supported for xero/google sessions")


class AssistedMfaRequest(BaseModel):
    code: str


@app.post("/sessions/{session_id}/assisted-mfa", response_model=AssistedLoginResponse)
async def assisted_mfa(session_id: str, req: AssistedMfaRequest) -> AssistedLoginResponse:
    """Attempt to submit an MFA code via Playwright (best-effort).

    noVNC remains the fallback for non-OTP challenges or UI drift.
    """
    sess = _sessions.get(session_id)
    if not sess:
        raise HTTPException(status_code=404, detail="session not found")
    await _ensure_not_expired(sess)
    if sess.provider == "xero":
        if not XERO_ASSISTED_FILL_ENABLED:
            raise HTTPException(
                status_code=409,
                detail="xero assisted-mfa disabled; complete challenge in remote browser",
            )
        code_loc = sess.page.locator(
            "input[autocomplete='one-time-code'], input[inputmode='numeric'], input[type='tel'], input[name*='code' i], input[id*='code' i]"
        ).first
        try:
            await code_loc.wait_for(state="visible", timeout=10_000)
            await code_loc.fill(req.code)
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"unable to locate MFA code input: {exc}")

        submitted = False
        for pattern in [r"(verify|continue|confirm|submit)", r"(next)"]:
            try:
                await sess.page.get_by_role("button", name=re.compile(pattern, re.I)).first.click(timeout=5_000)
                submitted = True
                break
            except Exception:
                continue
        if not submitted:
            try:
                await sess.page.locator("button[type='submit']").first.click(timeout=5_000)
            except Exception:
                pass

        try:
            await sess.page.wait_for_load_state("domcontentloaded", timeout=15_000)
        except Exception:
            pass
        await asyncio.sleep(1.0)

        final_url, page_html, blocked, authenticated = await _xero_auth_snapshot(sess)
        mfa_hint = await _xero_extract_mfa_hint(sess) if blocked == "mfa_required" else None
        return AssistedLoginResponse(
            authenticated=authenticated,
            final_url=final_url,
            blocked_reason=blocked,
            mfa_hint=mfa_hint,
        )

    if sess.provider == "google":
        code_loc = sess.page.locator(
            "input[autocomplete='one-time-code'], input[inputmode='numeric'], input[type='tel'], input[name*='code' i], input[id*='code' i]"
        ).first
        try:
            await code_loc.wait_for(state="visible", timeout=10_000)
            await code_loc.fill(req.code)
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"unable to locate Google MFA code input: {exc}")

        submitted = False
        for selector in [
            "#totpNext button",
            "#totpNext div[role='button']",
            "#idvPreregisteredPhoneNext button",
            "#idvPreregisteredPhoneNext div[role='button']",
        ]:
            try:
                await sess.page.locator(selector).first.click(timeout=5_000)
                submitted = True
                break
            except Exception:
                continue
        if not submitted:
            for pattern in [r"(verify|continue|confirm|submit|next|done)"]:
                try:
                    await sess.page.get_by_role("button", name=re.compile(pattern, re.I)).first.click(timeout=5_000)
                    submitted = True
                    break
                except Exception:
                    continue
        if not submitted:
            try:
                await sess.page.keyboard.press("Enter")
                submitted = True
            except Exception:
                pass

        try:
            await sess.page.wait_for_load_state("domcontentloaded", timeout=15_000)
        except Exception:
            pass
        await asyncio.sleep(1.0)

        final_url, page_html, blocked, authenticated = await _google_auth_snapshot(sess)
        mfa_hint = await _google_extract_mfa_hint(sess) if blocked == "mfa_required" else None
        return AssistedLoginResponse(
            authenticated=authenticated,
            final_url=final_url,
            blocked_reason=blocked,
            mfa_hint=mfa_hint,
        )

    raise HTTPException(status_code=400, detail="assisted-mfa is only supported for xero/google sessions")


class FillCredentialsRequest(BaseModel):
    email: str
    password: str


@app.post("/sessions/{session_id}/debug/keyboard-test")
async def keyboard_test(session_id: str) -> dict:
    """Open a local keyboard test page inside the remote browser.

    Purpose: diagnose VNC keyboard layout/mapping issues that can make passwords
    appear "incorrect" even when the user is typing the right secret.
    """
    sess = _sessions.get(session_id)
    if not sess:
        raise HTTPException(status_code=404, detail="session not found")
    await _ensure_not_expired(sess)
    provider_label = _provider_label(sess.provider)
    provider_login_url = _provider_login_url(sess.provider)

    html = """
<!doctype html>
<html>
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width,initial-scale=1,minimum-scale=1,maximum-scale=1,user-scalable=no,viewport-fit=cover" />
    <title>Keyboard Test</title>
    <style>
      body { font-family: system-ui, -apple-system, Segoe UI, Roboto, Helvetica, Arial; padding: 24px; }
      .box { max-width: 860px; margin: 0 auto; }
      textarea { width: 100%; height: 240px; font-size: 16px; padding: 12px; border-radius: 12px; border: 1px solid rgba(0,0,0,0.15); }
      code { background: rgba(0,0,0,0.06); padding: 2px 6px; border-radius: 6px; }
      .muted { color: rgba(0,0,0,0.55); font-size: 13px; }
    </style>
  </head>
  <body>
    <div class="box">
      <h2>Keyboard Test</h2>
      <p class="muted">
        Type your password here (temporarily) to verify the remote keyboard mapping matches what you expect.
        If characters differ, __PROVIDER_LABEL__ may reject your credentials even when they are correct.
      </p>
      <textarea autofocus placeholder="Type here..."></textarea>
      <p class="muted" style="margin-top: 10px;">
        Tip: if your password contains special characters (like <code>@</code>, <code>#</code>, <code>!</code>),
        verify those specifically.
      </p>
      <p class="muted">
        When done, go back to <code>__PROVIDER_LOGIN_URL__</code> and try again.
      </p>
    </div>
  </body>
</html>
""".strip()
    html = html.replace("__PROVIDER_LABEL__", provider_label).replace("__PROVIDER_LOGIN_URL__", provider_login_url)

    data_url = "data:text/html;charset=utf-8," + html.replace("#", "%23").replace("\n", "%0A")
    try:
        await sess.page.goto(data_url)
    except Exception:
        # As a fallback, open a new page to avoid navigation blockers.
        page = await sess.context.new_page()
        sess.page = page
        await page.goto(data_url)

    return {"ok": True}


@app.post("/sessions/{session_id}/debug/fill-credentials")
async def fill_credentials_no_submit(session_id: str, req: FillCredentialsRequest) -> dict:
    """Fill provider login fields without submitting.

    This is intended for manual takeover flows where VNC key mapping (e.g. Caps Lock)
    can make password typing unreliable.
    """
    sess = _sessions.get(session_id)
    if not sess:
        raise HTTPException(status_code=404, detail="session not found")
    await _ensure_not_expired(sess)

    if sess.provider != "xero":
        raise HTTPException(
            status_code=409,
            detail="fill-credentials is currently enabled for xero only",
        )

    email = (req.email or "").strip()
    password = req.password or ""
    if not email or not password:
        raise HTTPException(status_code=400, detail="email and password are required")

    login_url = _provider_login_url("xero")
    try:
        await sess.page.goto(login_url, wait_until="domcontentloaded")
    except TypeError:
        await sess.page.goto(login_url)

    email_loc = sess.page.locator("input[type='email'], input[name*='email' i], input#email").first
    pass_loc = sess.page.locator("input[type='password'], input[name*='password' i]").first

    try:
        await email_loc.wait_for(state="visible", timeout=10_000)
        await email_loc.fill(email)
    except Exception:
        try:
            await sess.page.get_by_label(re.compile("email", re.I)).fill(email)
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"unable to locate email input: {exc}")

    try:
        await pass_loc.wait_for(state="visible", timeout=10_000)
        await pass_loc.fill(password)
        try:
            await pass_loc.focus()
        except Exception:
            pass
    except Exception:
        try:
            await sess.page.get_by_label(re.compile("password", re.I)).fill(password)
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"unable to locate password input: {exc}")

    return {"ok": True, "provider": sess.provider, "login_url": login_url, "submitted": False}


@app.post("/sessions/{session_id}/debug/open-provider-login")
async def open_provider_login(session_id: str) -> dict:
    """Return the remote browser to the provider's login page.

    Useful after keyboard test navigation without requiring the user to type URLs via VNC.
    """
    sess = _sessions.get(session_id)
    if not sess:
        raise HTTPException(status_code=404, detail="session not found")
    await _ensure_not_expired(sess)

    login_url = _provider_login_url(sess.provider)
    try:
        await sess.page.goto(login_url, wait_until="domcontentloaded")
    except TypeError:
        await sess.page.goto(login_url)
    await asyncio.sleep(0.5)

    return {"ok": True, "provider": sess.provider, "login_url": login_url}


@app.post("/sessions/{session_id}/debug/open-xero-login")
async def open_xero_login(session_id: str) -> dict:
    """Backwards-compatible alias for legacy callers."""
    return await open_provider_login(session_id)


@app.on_event("shutdown")
async def shutdown() -> None:
    # Best-effort cleanup.
    for sid in list(_sessions.keys()):
        await _cleanup_session(sid)
    global _playwright
    if _playwright is not None:
        try:
            await _playwright.stop()
        except Exception:
            pass
        _playwright = None


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("AUTH_SERVICE_PORT", "8888")))
