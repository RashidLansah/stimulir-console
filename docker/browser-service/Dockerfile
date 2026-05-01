# Browser-Use Service Container
#
# Unified container for headed/headless browser automation:
# - growth-browser-service (headless, multi-worker)
# - agent-browser-service (headed, with VNC)
# - bookkeeper-browser-service (headless, single-worker)
#
# Features:
# - Python 3.11 with browser-use and playwright
# - Xvfb virtual display for headed browser (optional)
# - noVNC for live viewing (agent mode)
# - Multi-model support via HybrIE AI Studio

FROM ghcr.io/tosi-n/agent-ping:0.4.3 AS agent_ping_runtime
FROM ghcr.io/tosi-n/mailcli:v0.1.13 AS mailcli_runtime
FROM ghcr.io/tosi-n/accountingcli:v0.1.15 AS accountingcli_runtime
FROM ghcr.io/tosi-n/doccli:v0.1.2 AS doccli_runtime

FROM python:3.11-slim

# Install system dependencies for Playwright, VNC, and Terminal
RUN apt-get update && apt-get install -y \
    # Playwright dependencies
    libnss3 \
    libnspr4 \
    libatk1.0-0 \
    libatk-bridge2.0-0 \
    libcups2 \
    libdrm2 \
    libxkbcommon0 \
    libxcomposite1 \
    libxdamage1 \
    libxfixes3 \
    libxrandr2 \
    libgbm1 \
    libasound2 \
    libpango-1.0-0 \
    libcairo2 \
    fonts-liberation \
    # VNC dependencies (for single-worker mode)
    xvfb \
    x11vnc \
    novnc \
    websockify \
    # Window manager for tiled layout
    openbox \
    # Terminal emulator
    xterm \
    tmux \
    # X11 utilities for window management
    xdotool \
    x11-utils \
    # Recording dependencies
    ffmpeg \
    # Pillow dependencies (for multi-worker mode MJPEG streaming)
    libjpeg-dev \
    zlib1g-dev \
    libpng-dev \
    # Utilities
    procps \
    wget \
    curl \
    git \
    nodejs \
    npm \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Copy requirements first for better caching
COPY requirements.txt .

# BuildKit cache-buster: change this ARG value to force pip reinstall
ARG PIP_CACHE_BUST=2026-03-18-v3
RUN pip install --no-cache-dir -r requirements.txt

# Embed agent-ping so execution-engine can host browser + ping in one container.
COPY --from=agent_ping_runtime /usr/local/bin/agent-ping /usr/local/bin/agent-ping

# Embed Chat SDK runtime so execution-engine can host channel adapters in-process.
RUN mkdir -p /opt/embedded-chat-adapter
COPY embedded-chat-adapter/package.json /opt/embedded-chat-adapter/package.json
RUN cd /opt/embedded-chat-adapter && npm install --omit=dev
COPY embedded-chat-adapter /opt/embedded-chat-adapter

# Embed tool API code so execution-engine can expose mail/accounting endpoints
# without requiring extra containers.
COPY --from=mailcli_runtime /app /opt/tools/mailcli
COPY --from=accountingcli_runtime /app /opt/tools/accountingcli
COPY --from=doccli_runtime /app /opt/tools/doccli

# Patch embedded accountingcli OAuth-state expiry check for SQLite naive datetimes.
RUN python3 - <<'PY'
from pathlib import Path

path = Path("/opt/tools/accountingcli/app/main.py")
source = path.read_text(encoding="utf-8")
old = "    if row.expires_at < dt.datetime.now(dt.UTC):\n"
new = (
    "    expires_at = row.expires_at\n"
    "    if isinstance(expires_at, dt.datetime) and expires_at.tzinfo is None:\n"
    "        expires_at = expires_at.replace(tzinfo=dt.UTC)\n"
    "    if expires_at < dt.datetime.now(dt.UTC):\n"
)
if old not in source:
    raise SystemExit("Unable to patch embedded accountingcli OAuth state datetime check")
source = source.replace(old, new, 1)

if "import httpx\n" not in source:
    marker = "from uuid import UUID\n\n"
    if marker not in source:
        raise SystemExit("Unable to patch embedded accountingcli imports for httpx")
    source = source.replace(marker, "from uuid import UUID\n\nimport httpx\n\n", 1)

token_line = '        token = await exchange_code(provider, bits["code"])\n'
token_block = (
    "        try:\n"
    "            token = await exchange_code(provider, bits[\"code\"])\n"
    "        except httpx.HTTPStatusError as exc:\n"
    "            response = exc.response\n"
    "            detail = response.text if response is not None else str(exc)\n"
    "            status_code = response.status_code if response is not None else 502\n"
    "            raise HTTPException(status_code=status_code, detail=f\"OAuth token exchange failed: {detail}\") from exc\n"
)
if token_line not in source:
    raise SystemExit("Unable to patch embedded accountingcli token exchange error handling")
source = source.replace(token_line, token_block, 1)

path.write_text(source, encoding="utf-8")
PY

# Patch embedded doccli vendored choreo client to use httpx.Response.json() synchronously.
RUN python3 - <<'PY'
from pathlib import Path

path = Path("/opt/tools/doccli/vendor/choreo/client.py")
source = path.read_text(encoding="utf-8")
patched = source.replace("await response.json()", "response.json()")
if patched == source:
    raise SystemExit("Unable to patch embedded doccli choreo client response.json calls")
path.write_text(patched, encoding="utf-8")
PY

# Patch embedded doccli PDF extraction to fall back to PyPDF when docling is unavailable.
RUN python3 - <<'PY'
from pathlib import Path

path = Path("/opt/tools/doccli/app/docling_pipeline.py")
source = path.read_text(encoding="utf-8")
old = '    from docling.document_converter import DocumentConverter  # type: ignore\n\n    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=True) as f:\n        f.write(pdf_bytes)\n        f.flush()\n        converter = DocumentConverter()\n        result = converter.convert(f.name)\n        return result.document.export_to_markdown()\n'
new = '''    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=True) as f:\n        f.write(pdf_bytes)\n        f.flush()\n        try:\n            from docling.document_converter import DocumentConverter  # type: ignore\n        except ModuleNotFoundError:\n            from pypdf import PdfReader\n\n            reader = PdfReader(f.name)\n            pages = [(page.extract_text() or "").strip() for page in reader.pages]\n            text = "\\n\\n".join(part for part in pages if part).strip()\n            if not text:\n                raise RuntimeError("PDF extraction produced no text")\n            return text\n\n        converter = DocumentConverter()\n        result = converter.convert(f.name)\n        return result.document.export_to_markdown()\n'''
if old not in source:
    raise SystemExit("Unable to patch embedded doccli PDF extraction fallback")
path.write_text(source.replace(old, new, 1), encoding="utf-8")
PY

# Patch embedded doccli to process bank-statement jobs inline when requested.
RUN python3 - <<'PY'
from pathlib import Path

path = Path("/opt/tools/doccli/app/main.py")
source = path.read_text(encoding="utf-8")

old_imports = "import os\nfrom typing import Any\nfrom uuid import UUID\n"
new_imports = "import asyncio\nimport inspect\nimport logging\nimport os\nfrom typing import Any\nfrom uuid import UUID\n"
if old_imports not in source:
    raise SystemExit("Unable to patch embedded doccli imports for inline processing")
source = source.replace(old_imports, new_imports, 1)

old_worker_import = "from app.internal_auth import require_internal_api_key\n"
new_worker_import = "from app.internal_auth import require_internal_api_key\nfrom app.worker import process_job\n"
if old_worker_import not in source:
    raise SystemExit("Unable to patch embedded doccli worker import")
source = source.replace(old_worker_import, new_worker_import, 1)

anchor = 'app = FastAPI(title="doccli", version="0.1.0")\n\n\n@app.on_event("startup")\n'
insertion = '''app = FastAPI(title="doccli", version="0.1.0")\nlogger = logging.getLogger(__name__)\n\n\nclass _InlineCtx:\n    def __init__(self, data: dict[str, Any]):\n        self.data = data\n\n\nclass _InlineStep:\n    async def run(self, name: str, fn):\n        try:\n            result = fn()\n            if inspect.isawaitable(result):\n                return await result\n            return result\n        except Exception:\n            logger.exception("Inline doccli step failed: %s", name)\n            raise\n\n\nasync def _run_job_inline(job_id: str, business_profile_id: str, user_id: str) -> None:\n    try:\n        await process_job(\n            _InlineCtx(\n                {\n                    "job_id": job_id,\n                    "business_profile_id": business_profile_id,\n                    "user_id": user_id,\n                }\n            ),\n            _InlineStep(),\n        )\n    except Exception:\n        logger.exception("Inline doccli job failed: %s", job_id)\n\n\n@app.on_event("startup")\n'''
if anchor not in source:
    raise SystemExit("Unable to patch embedded doccli inline helper block")
source = source.replace(anchor, insertion, 1)

old_create = '''    event = await choreo.send(\n        "doccli.bank_statement.process",\n        {\n            "job_id": job.id,\n            "business_profile_id": str(body.business_profile_id),\n            "user_id": str(body.user_id),\n        },\n        idempotency_key=f"doccli:bank_statement:{job.id}",\n        user_id=str(body.user_id),\n    )\n\n    return {"job_id": job.id, "choreo_event_id": event.get("event_id"), "choreo_run_ids": event.get("run_ids")}\n'''
new_create = '''    if os.getenv("DOCCLI_PROCESS_INLINE", "").strip().lower() in {"1", "true", "yes", "on"}:\n        asyncio.create_task(_run_job_inline(job.id, str(body.business_profile_id), str(body.user_id)))\n        return {"job_id": job.id, "choreo_event_id": None, "choreo_run_ids": [], "processing_mode": "inline"}\n\n    event = await choreo.send(\n        "doccli.bank_statement.process",\n        {\n            "job_id": job.id,\n            "business_profile_id": str(body.business_profile_id),\n            "user_id": str(body.user_id),\n        },\n        idempotency_key=f"doccli:bank_statement:{job.id}",\n        user_id=str(body.user_id),\n    )\n\n    return {"job_id": job.id, "choreo_event_id": event.get("event_id"), "choreo_run_ids": event.get("run_ids")}\n'''
if old_create not in source:
    raise SystemExit("Unable to patch embedded doccli create_job inline processing block")
source = source.replace(old_create, new_create, 1)

path.write_text(source, encoding="utf-8")
PY

# Patch embedded doccli to avoid reusing stale Postgres connections after long
# local execution-engine uptime.
RUN python3 - <<'PY'
from pathlib import Path

path = Path("/opt/tools/doccli/app/db.py")
source = path.read_text(encoding="utf-8")
old = '        _engine = create_async_engine(settings.DOCCLI_DATABASE_URL, future=True, echo=False)\n'
new = '''        engine_kwargs = {"future": True, "echo": False}
        if not str(settings.DOCCLI_DATABASE_URL or "").startswith("sqlite"):
            engine_kwargs.update({"pool_pre_ping": True, "pool_recycle": 300})
        _engine = create_async_engine(settings.DOCCLI_DATABASE_URL, **engine_kwargs)
'''
if old not in source:
    raise SystemExit("Unable to patch embedded doccli database pool handling")
path.write_text(source.replace(old, new, 1), encoding="utf-8")
PY

# Install dependencies used by embedded tool APIs.
RUN pip install --no-cache-dir \
    "sqlalchemy[asyncio]>=2.0.25" \
    "pydantic-settings>=2.2.1" \
    "python-multipart>=0.0.9" \
    "aiosqlite>=0.20.0" \
    "cryptography>=42.0.0" \
    "boto3>=1.34.0" \
    "asyncpg>=0.29.0" \
    "pypdf>=5.0.0"

# Create directories for temporary files and playwright browsers
RUN mkdir -p /tmp/browser-sessions /opt/playwright-browsers

# Set playwright browsers path for all users
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/playwright-browsers

# Install Playwright dependencies first (as root)
RUN playwright install-deps chromium

# Install Playwright browsers
RUN playwright install chromium

# Copy application code
COPY . .

# Environment variables
ENV DISPLAY=:99
ENV HYBRIE_API_KEY=""
ENV VNC_PASSWORD="none"
ENV VNC_PORT=5900
ENV NOVNC_PORT=6080
ENV BROWSER_SERVICE_PORT=8888
ENV NO_COLOR=1

# Expose service ports
# 5900: VNC server
# 6080: noVNC web client
# 8888: browser execution API
# 8092: embedded Chat SDK adapter runtime (localhost only)
# 8001: embedded mailcli API
# 8002: embedded accountingcli API
# 8003: optional doccli API (disabled by default)
EXPOSE 5900 6080 8888 8001 8002 8003

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=30s --retries=3 \
    CMD bash -lc 'set -e; \
        curl -fsS http://localhost:8888/health >/dev/null; \
        if [ "${EXECUTION_ENGINE_ENABLE_CHAT_ADAPTER_RUNTIME:-true}" = "true" ]; then \
            curl -fsS "http://localhost:${CHAT_ADAPTER_PORT:-8092}/health" >/dev/null; \
        fi; \
        if [ "${EXECUTION_ENGINE_ENABLE_EMBEDDED_TOOLS:-true}" = "true" ] && [ "${EXECUTION_ENGINE_ENABLE_MAILCLI:-true}" = "true" ]; then \
            curl -fsS "http://localhost:${MAILCLI_PORT:-8001}/health" >/dev/null; \
        fi; \
        if [ "${EXECUTION_ENGINE_ENABLE_EMBEDDED_TOOLS:-true}" = "true" ] && [ "${EXECUTION_ENGINE_ENABLE_ACCOUNTINGCLI:-true}" = "true" ]; then \
            curl -fsS "http://localhost:${ACCOUNTINGCLI_PORT:-8002}/health" >/dev/null; \
        fi; \
        if [ "${EXECUTION_ENGINE_ENABLE_EMBEDDED_TOOLS:-true}" = "true" ] && [ "${EXECUTION_ENGINE_ENABLE_DOCCLI:-false}" = "true" ]; then \
            curl -fsS "http://localhost:${DOCCLI_PORT:-8003}/health" >/dev/null; \
        fi'

# Start with entrypoint script
COPY docker-entrypoint.sh /docker-entrypoint.sh
RUN chmod +x /docker-entrypoint.sh
ENTRYPOINT ["/docker-entrypoint.sh"]
