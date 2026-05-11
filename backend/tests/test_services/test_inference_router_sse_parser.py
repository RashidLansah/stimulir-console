import httpx
import pytest


async def _lines(values: list[str]):
    for value in values:
        yield value


@pytest.mark.asyncio
async def test_openai_compat_sse_parses_data_prefix_variants():
    from app.services.inference.router import _iter_openai_compat_sse_chunks

    chunks = [
        chunk
        async for chunk in _iter_openai_compat_sse_chunks(
            _lines(
                [
                    'data: {"choices":[{"delta":{"content":"Hi"}}]}',
                    'data:{"choices":[{"delta":{"content":" there"}}]}',
                    '  data: {"choices":[{"delta":{"content":"!"}}]}',
                    "data:[DONE]",
                ]
            )
        )
    ]

    assert chunks == [
        {"type": "content", "content": "Hi"},
        {"type": "content", "content": " there"},
        {"type": "content", "content": "!"},
        {"type": "done"},
    ]


@pytest.mark.asyncio
async def test_openai_compat_sse_done_without_content_yields_error():
    from app.services.inference.router import _iter_openai_compat_sse_chunks

    chunks = [chunk async for chunk in _iter_openai_compat_sse_chunks(_lines(["data:[DONE]"]))]
    assert chunks[0]["type"] == "error"
    assert chunks[0]["error"]
    assert chunks[1] == {"type": "done"}


@pytest.mark.asyncio
async def test_openai_compat_sse_emits_reasoning_deltas_with_kind():
    from app.services.inference.router import _iter_openai_compat_sse_chunks

    chunks = [
        chunk
        async for chunk in _iter_openai_compat_sse_chunks(
            _lines(
                [
                    'data: {"choices":[{"delta":{"reasoning":"step 1"}}]}',
                    'data: {"choices":[{"delta":{"content":"Hello"}}]}',
                    "data:[DONE]",
                ]
            )
        )
    ]

    assert chunks == [
        {"type": "content", "content": "step 1", "content_kind": "reasoning"},
        {"type": "content", "content": "Hello"},
        {"type": "done"},
    ]


@pytest.mark.asyncio
async def test_openai_compat_sse_coerces_structured_reasoning_delta():
    from app.services.inference.router import _iter_openai_compat_sse_chunks

    chunks = [
        chunk
        async for chunk in _iter_openai_compat_sse_chunks(
            _lines(
                [
                    'data: {"choices":[{"delta":{"reasoning_content":[{"text":"step "},{"text":"2"}]}}]}',
                    "data:[DONE]",
                ]
            )
        )
    ]

    assert chunks == [
        {"type": "content", "content": "step 2", "content_kind": "reasoning"},
        {"type": "done"},
    ]


def test_sanitize_provider_error_hides_upstream_vendor_url():
    from app.services.inference.router import HybrIEProvider

    provider = HybrIEProvider(base_url="http://hybrie.test", api_key="test")
    raw = (
        '{"error":{"message":"error sending request for url '
        '(https://api.studio.nebius.ai/v1/chat/completions): '
        'error trying to connect: unexpected EOF","provider":"nebius","type":"upstream_error"}}'
    )

    sanitized = provider._to_user_safe_error_text(raw, provider_name="hybrie")

    assert sanitized == "HybrIE is temporarily unavailable. Please retry."
    assert "nebius" not in sanitized.lower()
    assert "https://" not in sanitized


@pytest.mark.asyncio
async def test_post_chat_completion_retries_transient_unexpected_eof(monkeypatch):
    from app.services.inference.router import HybrIEProvider

    attempts = {"count": 0}

    class FakeResponse:
        def __init__(self, status_code: int, *, text: str = "", payload: dict | None = None):
            self.status_code = status_code
            self.text = text
            self._payload = payload or {}

        def json(self):
            return self._payload

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, *args, **kwargs):
            attempts["count"] += 1
            if attempts["count"] == 1:
                return FakeResponse(
                    502,
                    text='{"error":{"message":"error sending request for url (https://api.studio.nebius.ai/v1/chat/completions): unexpected EOF","provider":"nebius"}}',
                )
            return FakeResponse(
                200,
                payload={
                    "choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}],
                    "model": "MiniMaxAI/MiniMax-M2.5",
                    "usage": {"total_tokens": 3},
                },
            )

    monkeypatch.setattr("app.services.inference.router.httpx.AsyncClient", FakeAsyncClient)

    provider = HybrIEProvider(base_url="http://hybrie.test", api_key="test")
    ok, payload, error = await provider._post_chat_completion(
        base_urls=["http://hybrie.test/v1"],
        api_key="test",
        model="MiniMaxAI/MiniMax-M2.5",
        messages=[{"role": "user", "content": "Reply with ok"}],
    )

    assert attempts["count"] == 2
    assert ok is True
    assert payload is not None
    assert error is None


@pytest.mark.asyncio
async def test_post_chat_completion_falls_back_to_second_base_url_on_connect_error(monkeypatch):
    from app.services.inference.router import HybrIEProvider

    attempted_urls: list[str] = []

    class FakeResponse:
        status_code = 200

        def json(self):
            return {
                "choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}],
                "model": "MiniMaxAI/MiniMax-M2.5",
                "usage": {"total_tokens": 3},
            }

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url, *args, **kwargs):
            attempted_urls.append(url)
            if url.startswith("http://primary.test"):
                raise httpx.ConnectError("connection refused")
            return FakeResponse()

    monkeypatch.setattr("app.services.inference.router.httpx.AsyncClient", FakeAsyncClient)

    provider = HybrIEProvider(base_url="http://primary.test", api_key="test")
    ok, payload, error = await provider._post_chat_completion(
        base_urls=["http://primary.test/v1", "http://fallback.test/v1"],
        api_key="test",
        model="MiniMaxAI/MiniMax-M2.5",
        messages=[{"role": "user", "content": "Reply with ok"}],
    )

    assert attempted_urls == [
        "http://primary.test/v1/chat/completions",
        "http://fallback.test/v1/chat/completions",
    ]
    assert ok is True
    assert payload is not None
    assert error is None


@pytest.mark.asyncio
async def test_post_chat_completion_falls_back_on_execution_mode_rejection(monkeypatch):
    from app.services.inference.router import HybrIEProvider

    attempted_urls: list[str] = []

    class FakeResponse:
        def __init__(self, status_code: int, *, text: str = "", payload: dict | None = None):
            self.status_code = status_code
            self.text = text
            self._payload = payload or {}

        def json(self):
            return self._payload

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url, *args, **kwargs):
            attempted_urls.append(url)
            if url.startswith("http://primary.test"):
                return FakeResponse(
                    400,
                    text=(
                        '{"error":{"field":"x-hybrie-execution-mode",'
                        '"message":"execution mode local is not allowed",'
                        '"supported_execution_modes":["cloud"]}}'
                    ),
                )
            return FakeResponse(
                200,
                payload={
                    "choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}],
                    "model": "MiniMaxAI/MiniMax-M2.5",
                    "usage": {"total_tokens": 3},
                },
            )

    monkeypatch.setattr("app.services.inference.router.httpx.AsyncClient", FakeAsyncClient)

    provider = HybrIEProvider(base_url="http://primary.test", api_key="test")
    ok, payload, error = await provider._post_chat_completion(
        base_urls=["http://primary.test/v1", "http://fallback.test/v1"],
        api_key="test",
        model="MiniMaxAI/MiniMax-M2.5",
        messages=[{"role": "user", "content": "Reply with ok"}],
        metadata={"execution_mode": "local"},
    )

    assert attempted_urls == [
        "http://primary.test/v1/chat/completions",
        "http://fallback.test/v1/chat/completions",
    ]
    assert ok is True
    assert payload is not None
    assert error is None


@pytest.mark.asyncio
async def test_post_chat_completion_preserves_execution_mode_error_after_fallback_exhaustion(monkeypatch):
    from app.services.inference.router import HybrIEProvider

    attempted_urls: list[str] = []

    class FakeResponse:
        def __init__(self, status_code: int, *, text: str = ""):
            self.status_code = status_code
            self.text = text

        def json(self):
            return {}

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url, *args, **kwargs):
            attempted_urls.append(url)
            if url.startswith("http://primary.test"):
                return FakeResponse(
                    400,
                    text=(
                        '{"error":{"field":"x-hybrie-execution-mode",'
                        '"message":"execution mode cloud is not allowed",'
                        '"supported_execution_modes":["local"]}}'
                    ),
                )
            return FakeResponse(404, text="not found")

    monkeypatch.setattr("app.services.inference.router.httpx.AsyncClient", FakeAsyncClient)

    provider = HybrIEProvider(base_url="http://primary.test", api_key="test")
    ok, payload, error = await provider._post_chat_completion(
        base_urls=["http://primary.test/v1", "http://fallback.test/v1"],
        api_key="test",
        model="MiniMaxAI/MiniMax-M2.5",
        messages=[{"role": "user", "content": "Reply with ok"}],
    )

    assert attempted_urls == [
        "http://primary.test/v1/chat/completions",
        "http://fallback.test/v1/chat/completions",
    ]
    assert ok is False
    assert payload is None
    assert error is not None
    assert "x-hybrie-execution-mode" in error
    assert "supported_execution_modes" in error
