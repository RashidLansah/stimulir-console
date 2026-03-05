import json
import logging
import os
from pathlib import Path
from typing import Dict

logger = logging.getLogger(__name__)
_SECRETS_BOOTSTRAP_KEYS = (
    "USE_AWS_SECRETS_MANAGER",
    "AWS_SECRETS_MANAGER_SECRET_IDS",
    "AWS_REGION",
)
_EMPTY_MARKERS = {"", "changeme", "replace_me", "todo", "placeholder"}


def _is_true(value: str) -> bool:
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _is_unset(value: str | None) -> bool:
    if value is None:
        return True
    return value.strip().lower() in _EMPTY_MARKERS


def _parse_secret_payload(secret_string: str) -> Dict[str, str]:
    try:
        data = json.loads(secret_string)
        if isinstance(data, dict):
            return {str(k): str(v) for k, v in data.items() if v is not None}
    except json.JSONDecodeError:
        pass

    parsed: Dict[str, str] = {}
    for raw_line in secret_string.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip("\"'")
        if key:
            parsed[key] = value
    return parsed


def _load_bootstrap_env_from_dotenv() -> None:
    missing_keys = [key for key in _SECRETS_BOOTSTRAP_KEYS if os.getenv(key) is None]
    if not missing_keys:
        return

    env_file = Path(os.getenv("SECRETS_BOOTSTRAP_ENV_FILE", ".env"))
    if not env_file.exists():
        return

    try:
        parsed = _parse_secret_payload(env_file.read_text(encoding="utf-8"))
    except Exception as exc:  # pragma: no cover
        logger.warning("Unable to read %s for secrets bootstrap: %s", env_file, exc)
        return

    for key in missing_keys:
        value = parsed.get(key)
        if value is not None and value != "":
            os.environ[key] = value


def preload_secrets_into_env() -> None:
    _load_bootstrap_env_from_dotenv()

    enabled = os.getenv("USE_AWS_SECRETS_MANAGER", "false")
    if not _is_true(enabled):
        return

    raw_ids = os.getenv("AWS_SECRETS_MANAGER_SECRET_IDS", "")
    secret_ids = [secret_id.strip() for secret_id in raw_ids.split(",") if secret_id.strip()]
    if not secret_ids:
        logger.warning("USE_AWS_SECRETS_MANAGER is enabled but no secret ids were configured")
        return

    region = os.getenv("AWS_REGION", "eu-west-2")
    override_existing = _is_true(os.getenv("AWS_SECRETS_MANAGER_OVERRIDE_EXISTING", "true"))

    try:
        import boto3
    except Exception as exc:  # pragma: no cover
        logger.warning("Unable to import boto3 for Secrets Manager preload: %s", exc)
        return

    client = boto3.client("secretsmanager", region_name=region)

    for secret_id in secret_ids:
        try:
            response = client.get_secret_value(SecretId=secret_id)
        except Exception as exc:  # pragma: no cover
            logger.warning("Failed to fetch secret %s: %s", secret_id, exc)
            continue

        payload = response.get("SecretString")
        if not payload:
            logger.warning("Secret %s does not contain SecretString payload", secret_id)
            continue

        parsed = _parse_secret_payload(payload)
        if not parsed:
            logger.warning("Secret %s payload could not be parsed into key/value pairs", secret_id)
            continue

        loaded_count = 0
        skipped_count = 0
        for key, value in parsed.items():
            if not key:
                continue
            if override_existing or _is_unset(os.getenv(key)):
                os.environ[key] = value
                loaded_count += 1
            else:
                skipped_count += 1

        logger.info(
            "Loaded %s settings from Secrets Manager secret %s (skipped=%s, override_existing=%s)",
            loaded_count,
            secret_id,
            skipped_count,
            override_existing,
        )
