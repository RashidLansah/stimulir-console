"""
Unified token-payload reader for FinanceOAuthConnection rows.

Prefers the DB-encrypted column (token_data_encrypted) and falls back to the
legacy AWS Secrets Manager path (secret_name) for connections that have not
been migrated yet.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from app.models.finance_oauth import FinanceOAuthConnection
from app.services.integration_crypto import decrypt_secret

logger = logging.getLogger(__name__)


def get_connection_token_payload(connection: FinanceOAuthConnection) -> dict[str, Any]:
    """Return the decrypted token payload for *connection*.

    Resolution order:
    1. ``connection.token_data_encrypted`` -- AES-GCM blob stored in Postgres.
    2. ``connection.secret_name`` -- legacy AWS Secrets Manager reference.
    3. Empty dict if neither source is available.
    """
    # ---- 1. Try DB-encrypted column (preferred) ----
    if connection.token_data_encrypted:
        try:
            raw = decrypt_secret(connection.token_data_encrypted)
            payload = json.loads(raw)
            if isinstance(payload, dict):
                return payload
            logger.warning(
                "token_data_encrypted for connection %s decoded to non-dict type",
                connection.id,
            )
        except Exception:
            logger.exception(
                "Failed to decrypt token_data_encrypted for connection %s",
                connection.id,
            )

    # ---- 2. Fall back to AWS Secrets Manager (legacy) ----
    if connection.secret_name:
        try:
            from app.services.business_oauth_secrets import get_secret_payload

            return get_secret_payload(secret_name=connection.secret_name)
        except Exception:
            logger.exception(
                "Failed to fetch legacy secret %s for connection %s",
                connection.secret_name,
                connection.id,
            )

    return {}
