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
