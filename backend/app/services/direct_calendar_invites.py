from __future__ import annotations

import json
from typing import Any

from fastapi.responses import StreamingResponse


def build_direct_capability_stream(
    *,
    invocation_id: str,
    capability_key: str,
    args: dict[str, Any],
    result: dict[str, Any],
    assistant_text: str,
) -> StreamingResponse:
    async def event_stream():
        yield f"data: {json.dumps({'type': 'phase', 'phase': 'reasoning'})}\n\n"
        yield f"data: {json.dumps({'type': 'tool_call_start', 'tool_call_id': f'{capability_key}:{invocation_id}', 'tool_name': capability_key, 'arguments': args})}\n\n"
        cards = result.get("cards") if isinstance(result, dict) else None
        if isinstance(cards, list) and cards:
            yield f"data: {json.dumps({'type': 'ext_app_cards', 'capability': capability_key, 'invocationId': invocation_id, 'cards': cards})}\n\n"
        tool_result_payload = dict(result) if isinstance(result, dict) else {"success": True}
        if isinstance(cards, list) and cards:
            tool_result_payload = {
                **tool_result_payload,
                "_extAppCards": cards,
                "_invocationId": invocation_id,
            }
        yield f"data: {json.dumps({'type': 'tool_call_result', 'tool_call_id': f'{capability_key}:{invocation_id}', 'tool_name': capability_key, 'result': tool_result_payload, 'success': bool(tool_result_payload.get('success', True))})}\n\n"
        ui_actions = result.get("uiActions") if isinstance(result, dict) else None
        if isinstance(ui_actions, list) and ui_actions:
            for action in ui_actions:
                if isinstance(action, dict) and action.get("type") == "toast" and action.get("message"):
                    yield f"data: {json.dumps({'type': 'message_delta', 'delta': ''})}\n\n"
                    break
        yield f"data: {json.dumps({'type': 'message_delta', 'delta': assistant_text})}\n\n"
        yield f"data: {json.dumps({'type': 'message_complete'})}\n\n"
        yield f"data: {json.dumps({'type': 'done'})}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
