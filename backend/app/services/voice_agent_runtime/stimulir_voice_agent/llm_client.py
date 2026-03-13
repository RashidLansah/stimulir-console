from __future__ import annotations

import json
import os
from typing import Any

import httpx


def _coerce_message_content(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        parts: list[str] = []
        for item in value:
            if isinstance(item, str):
                parts.append(item)
                continue
            if isinstance(item, dict):
                text = item.get("text")
                if isinstance(text, str) and text.strip():
                    parts.append(text.strip())
        return "\n".join(part for part in parts if part).strip()
    return ""


class VoiceRuntimeLlmClient:
    def __init__(self) -> None:
        self.base_url = (
            str(
                os.getenv("HYBRIE_API_URL")
                or os.getenv("HYBRIE_ENDPOINT")
                or "http://127.0.0.1:8001"
            )
            .strip()
            .rstrip("/")
        )
        self.api_key = str(os.getenv("HYBRIE_API_KEY") or "hybrie").strip()
        self.model = str(os.getenv("STIMULIR_VOICE_MODEL") or "MiniMaxAI/MiniMax-M2.1").strip()
        self.timeout_seconds = max(
            5.0,
            float(os.getenv("STIMULIR_VOICE_LLM_TIMEOUT_SECONDS") or "45"),
        )
        self.max_tokens = max(256, int(os.getenv("STIMULIR_VOICE_MAX_TOKENS") or "4096"))

    def is_configured(self) -> bool:
        return bool(self.base_url and self.api_key and self.model)

    async def _request(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.2,
        max_tokens: int | None = None,
        json_mode: bool = False,
    ) -> dict[str, Any]:
        if not self.is_configured():
            raise RuntimeError("Voice runtime LLM is not configured.")

        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": temperature,
            "top_p": 0.9,
            "stream": False,
            "max_tokens": max_tokens or self.max_tokens,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            response = await client.post(
                f"{self.base_url}/v1/chat/completions",
                json=payload,
                headers=headers,
            )

        if response.status_code >= 400:
            detail = (response.text or "").strip() or f"status={response.status_code}"
            raise RuntimeError(f"Voice runtime LLM request failed: {detail[:600]}")

        try:
            parsed = response.json()
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError("Voice runtime LLM returned invalid JSON.") from exc

        if not isinstance(parsed, dict):
            raise RuntimeError("Voice runtime LLM returned an unexpected payload.")
        return parsed

    async def complete_text(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.2,
        max_tokens: int | None = None,
    ) -> str:
        payload = await self._request(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=temperature,
            max_tokens=max_tokens,
            json_mode=False,
        )
        choices = payload.get("choices")
        if not isinstance(choices, list) or not choices:
            raise RuntimeError("Voice runtime LLM returned no choices.")
        choice = choices[0] if isinstance(choices[0], dict) else {}
        message = choice.get("message") if isinstance(choice, dict) else {}
        content = _coerce_message_content(message.get("content") if isinstance(message, dict) else "")
        if not content:
            raise RuntimeError("Voice runtime LLM returned empty assistant content.")
        return content

    async def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.2,
        max_tokens: int | None = None,
    ) -> dict[str, Any]:
        payload = await self._request(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=temperature,
            max_tokens=max_tokens,
            json_mode=True,
        )
        choices = payload.get("choices")
        if not isinstance(choices, list) or not choices:
            raise RuntimeError("Voice runtime LLM returned no JSON choices.")
        choice = choices[0] if isinstance(choices[0], dict) else {}
        message = choice.get("message") if isinstance(choice, dict) else {}
        json_text = _coerce_message_content(message.get("content") if isinstance(message, dict) else "")
        try:
            parsed = json.loads(json_text)
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"Voice runtime LLM returned malformed JSON: {json_text[:600]}") from exc
        if not isinstance(parsed, dict):
            raise RuntimeError("Voice runtime LLM JSON response must be an object.")
        return parsed
