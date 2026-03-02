from __future__ import annotations

import asyncio
import html
import logging
from email.utils import formataddr

from app.core.config import settings

logger = logging.getLogger(__name__)


def normalize_invite_email(email: str) -> str:
    return str(email or "").strip().lower()


def _build_ses_source() -> str:
    from_email = (settings.AWS_SES_FROM_EMAIL or "").strip()
    if not from_email:
        raise RuntimeError("AWS_SES_FROM_EMAIL is not configured")
    from_name = (getattr(settings, "AWS_SES_FROM_NAME", "") or "").strip()
    return formataddr((from_name, from_email)) if from_name else from_email


def _build_invite_html(
    *,
    profile_name: str,
    role: str,
    inviter_label: str,
    invitee_email: str,
    login_url: str,
) -> str:
    safe_profile = html.escape(profile_name)
    safe_role = html.escape(role)
    safe_inviter = html.escape(inviter_label)
    safe_email = html.escape(invitee_email)
    safe_url = html.escape(login_url)
    return f"""
    <!doctype html>
    <html>
      <body style="margin:0;background:#0f172a;font-family:Inter,system-ui,-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;">
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="background:#0f172a;padding:28px 0;">
          <tr>
            <td align="center">
              <table role="presentation" width="620" cellspacing="0" cellpadding="0" border="0" style="width:min(92%,620px);background:#ffffff;border-radius:16px;overflow:hidden;box-shadow:0 18px 40px rgba(0,0,0,0.12);">
                <tr>
                  <td style="height:8px;background:linear-gradient(90deg,#c9a07a 0%, #FFC800 50%, #FFB700 100%);"></td>
                </tr>
                <tr>
                  <td style="padding:30px 32px 24px 32px;">
                    <p style="margin:0 0 12px;font-size:12px;color:#6b7280;">Stimulir Console</p>
                    <h1 style="margin:0;font-size:26px;line-height:1.2;color:#111827;">You're invited to join {safe_profile}</h1>
                    <p style="margin:10px 0 0;font-size:14px;color:#6b7280;">{safe_inviter} invited you as <strong>{safe_role}</strong>.</p>
                  </td>
                </tr>
                <tr>
                  <td style="padding:0 32px 20px 32px;">
                    <p style="margin:0 0 12px;color:#1f2937;">Use <strong>{safe_email}</strong> to sign up or sign in. Once authenticated, you'll be added to this team automatically.</p>
                    <a href="{safe_url}" style="display:inline-block;padding:12px 20px;background:linear-gradient(135deg,#c9a07a 0%,#FFC800 45%,#f97316 100%);color:#1d1d1d;font-weight:700;border-radius:10px;text-decoration:none;font-size:14px;">Open Stimulir</a>
                  </td>
                </tr>
                <tr>
                  <td style="background:#f8fafc;padding:18px 32px;color:#6b7280;font-size:11px;">
                    If you weren't expecting this invite, you can ignore this email.
                  </td>
                </tr>
              </table>
            </td>
          </tr>
        </table>
      </body>
    </html>
    """


async def send_profile_invite_email(
    *,
    invitee_email: str,
    profile_name: str,
    role: str,
    inviter_label: str,
) -> bool:
    normalized_email = normalize_invite_email(invitee_email)
    if not normalized_email:
        return False

    try:
        import boto3
    except ImportError:
        logger.warning("boto3 not installed; skipping profile invite email")
        return False

    login_url = f"{str(settings.APP_BASE_URL).rstrip('/') or ''}/login"
    if not login_url.startswith("http://") and not login_url.startswith("https://"):
        logger.warning("APP_BASE_URL is not configured; skipping profile invite email")
        return False

    subject = f"Invitation to join {profile_name} on Stimulir"
    html_body = _build_invite_html(
        profile_name=profile_name,
        role=role,
        inviter_label=inviter_label,
        invitee_email=normalized_email,
        login_url=login_url,
    )
    text_body = (
        f"{inviter_label} invited you to join {profile_name} on Stimulir as {role}.\n\n"
        f"Use {normalized_email} to sign up or sign in, then you'll be added automatically.\n"
        f"{login_url}\n"
    )

    source = _build_ses_source()

    def _send():
        ses = boto3.client("ses", region_name=settings.AWS_REGION)
        return ses.send_email(
            Source=source,
            Destination={"ToAddresses": [normalized_email]},
            Message={
                "Subject": {"Data": subject, "Charset": "UTF-8"},
                "Body": {
                    "Html": {"Data": html_body, "Charset": "UTF-8"},
                    "Text": {"Data": text_body, "Charset": "UTF-8"},
                },
            },
        )

    try:
        await asyncio.to_thread(_send)
        return True
    except Exception as exc:
        logger.warning("Failed to send profile invite email to %s: %s", normalized_email, exc)
        return False
