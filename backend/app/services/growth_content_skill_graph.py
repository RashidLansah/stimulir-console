from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any, Awaitable, Callable

from app.core.config import settings
from app.services.growth_llm import GrowthLLMClient

CONTENT_CHAIN_SKILL_ID = "growth.content_chain.v1"
CONTENT_CHAIN_ARTIFACT_TYPE = "content_chain"
CONTENT_CHAIN_MARKDOWN_MIME = "text/markdown"
DEFAULT_CONTENT_PLATFORMS: tuple[str, ...] = (
    "x",
    "linkedin",
    "newsletter",
    "youtube",
    "instagram",
    "tiktok",
    "threads",
    "facebook",
)

PROMPT_ROOT = Path(__file__).resolve().parent.parent / "prompts" / "growth" / "content_skill_graph"
SKILL_ROOT = Path(__file__).resolve().parents[2] / "skills" / "growth_content_chain"

_PLATFORM_ALIASES: dict[str, str] = {
    "x": "x",
    "twitter": "x",
    "twitter_x": "x",
    "twitter/x": "x",
    "linkedin": "linkedin",
    "linked_in": "linkedin",
    "substack": "newsletter",
    "newsletter": "newsletter",
    "email": "newsletter",
    "youtube": "youtube",
    "yt": "youtube",
    "instagram": "instagram",
    "ig": "instagram",
    "tiktok": "tiktok",
    "tik_tok": "tiktok",
    "threads": "threads",
    "facebook": "facebook",
    "fb": "facebook",
}

_COMMON_GRAPH_FILES: tuple[str, ...] = (
    "index.md",
    "voice/brand-voice.md",
    "voice/platform-tone.md",
    "engine/hooks.md",
    "engine/repurpose.md",
    "engine/content-types.md",
    "engine/scheduling.md",
    "audience/builders.md",
    "audience/casual.md",
)

_PLATFORM_FORMATS: dict[str, str] = {
    "x": "thread",
    "linkedin": "post",
    "newsletter": "newsletter",
    "youtube": "video_outline",
    "instagram": "carousel",
    "tiktok": "short_video",
    "threads": "community_post",
    "facebook": "community_post",
}

_PLATFORM_LABELS: dict[str, str] = {
    "x": "X",
    "linkedin": "LinkedIn",
    "newsletter": "Substack / Newsletter",
    "youtube": "YouTube",
    "instagram": "Instagram",
    "tiktok": "TikTok",
    "threads": "Threads",
    "facebook": "Facebook",
}

_PLATFORM_MAX_TOKENS: dict[str, int] = {
    "newsletter": 5200,
    "youtube": 3600,
    "instagram": 3200,
    "x": 2800,
    "linkedin": 3000,
    "tiktok": 2600,
    "threads": 2400,
    "facebook": 2600,
}


class ContentChainGenerationError(RuntimeError):
    """Raised when the content-chain skill cannot produce usable output."""


ContentChainProgressCallback = Callable[[dict[str, Any]], Awaitable[None]]


def _normalize_platform_name(value: Any) -> str | None:
    text = str(value or "").strip().lower()
    if not text:
        return None
    key = re.sub(r"[^a-z0-9/]+", "_", text).strip("_")
    return _PLATFORM_ALIASES.get(key)


def normalize_content_platforms(values: Any) -> list[str]:
    if values is None:
        return list(DEFAULT_CONTENT_PLATFORMS)
    if isinstance(values, str):
        raw_values = re.split(r"[,/|]+|\band\b", values)
    elif isinstance(values, (list, tuple, set)):
        raw_values = list(values)
    else:
        raw_values = []

    normalized: list[str] = []
    seen: set[str] = set()
    for raw_value in raw_values:
        platform = _normalize_platform_name(raw_value)
        if not platform or platform in seen:
            continue
        seen.add(platform)
        normalized.append(platform)

    return normalized or list(DEFAULT_CONTENT_PLATFORMS)


def _read_graph_file(relative_path: str) -> str:
    path = PROMPT_ROOT / relative_path
    if not path.exists():
        raise ContentChainGenerationError(f"Missing content skill graph file: {relative_path}")
    return path.read_text(encoding="utf-8")


def build_content_skill_context(platforms: list[str]) -> str:
    selected_files = [*_COMMON_GRAPH_FILES]
    selected_files.extend(f"platforms/{platform}.md" for platform in platforms)

    sections: list[str] = []
    for relative_path in selected_files:
        content = _read_graph_file(relative_path).strip()
        sections.append(f"<skill_node path=\"{relative_path}\">\n{content}\n</skill_node>")
    return "\n\n".join(sections)


def _safe_text(value: Any, limit: int = 4000) -> str:
    text = str(value or "").strip()
    if len(text) <= limit:
        return text
    return f"{text[:limit].rstrip()}\n[truncated]"


def _clean_text_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    if isinstance(value, tuple):
        return [str(item).strip() for item in value if str(item).strip()]
    if isinstance(value, str):
        return [line.strip(" -\t") for line in value.splitlines() if line.strip(" -\t")]
    return []


def _platform_label(platform: Any) -> str:
    key = _normalize_platform_name(platform) or str(platform or "").strip().lower()
    return _PLATFORM_LABELS.get(key) or key.replace("_", " ").title() or "Platform"


def _read_markdown_template() -> str:
    path = SKILL_ROOT / "artifact_template.md"
    if path.exists():
        return path.read_text(encoding="utf-8")
    return (
        "# {{TITLE}}\n\n"
        "{{CONTENT_BRIEF}}\n\n---\n\n"
        "{{PLATFORM_OUTPUTS}}\n\n---\n\n"
        "## Response Simulation\n\n{{SIMULATION}}\n\n"
        "## Litmus Tests\n\n{{LITMUS_TESTS}}\n\n"
        "## Ship Sequence\n\n{{SHIP_SEQUENCE}}\n\n"
        "---\n\n{{FOOTER}}\n"
    )


def _markdown_block(value: Any, empty: str = "Not supplied.") -> str:
    text = str(value or "").strip()
    return text or empty


def _markdown_fenced_block(value: Any, empty: str = "Not supplied.") -> str:
    text = _markdown_block(value, empty=empty)
    longest_backtick_run = max((len(match.group(0)) for match in re.finditer(r"`+", text)), default=0)
    fence = "`" * max(3, longest_backtick_run + 1)
    return f"{fence}\n{text}\n{fence}"


def _markdown_list(items: Any, empty: str = "None recorded.") -> str:
    cleaned = _clean_text_list(items)
    if not cleaned:
        return empty
    return "\n".join(f"- {item}" for item in cleaned)


def _slugify_identifier(value: Any, fallback: str = "content-chain") -> str:
    text = str(value or "").strip().lower()
    slug = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    return slug or fallback


def _brief_line(label: str, value: Any) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    return f"- **{label}:** {text}"


def _format_content_brief(payload: dict[str, Any]) -> str:
    source = payload.get("source") if isinstance(payload.get("source"), dict) else {}
    run_order = [
        _platform_label(item)
        for item in (payload.get("run_order") or payload.get("platforms") or [])
        if str(item or "").strip()
    ]
    lines = [
        f"> Topic: **{_markdown_block(payload.get('topic'), empty='Untitled content chain')}**",
        *([f"> Anchor concepts: {payload.get('anchor')}"] if str(payload.get("anchor") or "").strip() else []),
        *([f"> Angle: {payload.get('angle')}"] if str(payload.get("angle") or "").strip() else []),
        *([f"> Audience: {payload.get('audience')}"] if str(payload.get("audience") or "").strip() else []),
        *([f"> Run order: {' -> '.join(run_order)}"] if run_order else []),
        *([f"> Source: **{source.get('title')}**"] if str(source.get("title") or "").strip() else []),
        *([f"> Source URL: {source.get('url')}"] if str(source.get("url") or "").strip() else []),
    ]
    guardrails = _clean_text_list(payload.get("guardrails"))
    if guardrails:
        lines.extend([">", "> **IP guardrails applied:**"])
        lines.extend(f"> - {item}" for item in guardrails)
    summary = str(payload.get("summary") or "").strip()
    if summary:
        lines.extend(["", summary])
    return "\n".join(lines).strip() or "> Topic: **Untitled content chain**"


def _format_platform_outputs(payload: dict[str, Any]) -> str:
    outputs = payload.get("platform_outputs")
    if not isinstance(outputs, list) or not outputs:
        return "No platform drafts were generated."

    sections: list[str] = []
    for index, output in enumerate(outputs, start=1):
        if not isinstance(output, dict):
            continue
        platform = _platform_label(output.get("platform"))
        format_label = str(output.get("format") or "").replace("_", " ").strip()
        title = str(output.get("title") or "").strip()
        section_title = f"## {index}. {platform}"
        if title:
            section_title = f"{section_title} — {title}"
        chunks = [
            section_title,
            "",
            *([f"**Format:** {format_label}"] if format_label else []),
        ]

        hook = str(output.get("hook") or "").strip()
        if hook:
            chunks.extend(["", f"**Hook:** {hook}"])

        body = _markdown_fenced_block(output.get("body"))
        chunks.extend(["", body])

        cta = str(output.get("cta") or "").strip()
        if cta:
            chunks.extend(["", "**CTA**", "", cta])

        best_time = str(output.get("best_time") or "").strip()
        notes = str(output.get("notes") or "").strip()
        asset_suggestion = str(output.get("asset_suggestion") or "").strip()
        expected_response = str(output.get("expected_response") or "").strip()

        logistics: list[str] = []
        if best_time:
            logistics.append(f"- **Best time:** {best_time}")
        if asset_suggestion:
            logistics.append(f"- **Asset suggestion:** {asset_suggestion}")
        if notes:
            logistics.append(f"- **Notes:** {notes}")
        if logistics:
            chunks.extend(["", "**Publishing notes**", "", "\n".join(logistics)])

        if expected_response:
            chunks.extend(["", "**Expected response**", "", expected_response])

        risks = _clean_text_list(output.get("risks"))
        if risks:
            chunks.extend(["", "**Risks**", "", _markdown_list(risks)])

        reuse_notes = _clean_text_list(output.get("reuse_notes"))
        if reuse_notes:
            chunks.extend(["", "**Reuse notes**", "", _markdown_list(reuse_notes)])

        sections.append("\n".join(chunks).strip())

    return "\n\n".join(sections) or "No platform drafts were generated."


def _format_simulation(payload: dict[str, Any]) -> str:
    simulation = payload.get("simulation") if isinstance(payload.get("simulation"), dict) else {}
    lines = [
        _brief_line("Primary audience", simulation.get("primary_audience")),
        _brief_line("Expected response", simulation.get("expected_response")),
    ]
    risk_lines = _markdown_list(simulation.get("risks"), empty="")
    if risk_lines:
        lines.extend(["", "**Risks**", "", risk_lines])
    return "\n".join(line for line in lines if line is not None).strip() or "No response simulation was supplied."


def _format_ship_sequence(payload: dict[str, Any]) -> str:
    outputs = payload.get("platform_outputs")
    if not isinstance(outputs, list) or not outputs:
        return "No ship sequence was generated."
    rows = [
        "| Order | Platform | Best time | Asset |",
        "|---:|---|---|---|",
    ]
    for index, output in enumerate(outputs, start=1):
        if not isinstance(output, dict):
            continue
        platform = _platform_label(output.get("platform"))
        best_time = str(output.get("best_time") or "TBD").replace("|", "\\|").strip() or "TBD"
        asset = str(output.get("asset_suggestion") or "Native platform asset").replace("|", "\\|").strip() or "Native platform asset"
        rows.append(f"| {index} | {platform} | {best_time} | {asset} |")
    return "\n".join(rows)


def _format_litmus_tests(payload: dict[str, Any]) -> str:
    outputs = payload.get("platform_outputs") if isinstance(payload.get("platform_outputs"), list) else []
    platforms = [_platform_label(output.get("platform")) for output in outputs if isinstance(output, dict)]
    simulation = payload.get("simulation") if isinstance(payload.get("simulation"), dict) else {}
    reuse_plan = _clean_text_list(simulation.get("reuse_plan"))
    lines = [
        "### Test 1 — Are these platform-native, not reformatted clones?",
        "",
        *([f"- {platform}: distinct entry point and format." for platform in platforms] or ["- No platform outputs were available to test."]),
        "",
        "### Test 2 — Can the chain survive partial publishing?",
        "",
        "- The chain should still make sense if only the strongest long-form and strongest short-form pieces ship.",
        "- Reuse should flow from the best-performing hook into the next platform, not force every channel to repeat the same copy.",
    ]
    if reuse_plan:
        lines.extend(["", "### Reuse plan", "", _markdown_list(reuse_plan)])
    return "\n".join(lines)


def render_content_chain_markdown(
    payload: dict[str, Any],
    *,
    title: str | None = None,
) -> str:
    """Render a Content Skill Graph payload into the skill-owned markdown artifact format."""
    safe_payload = dict(payload or {})
    artifact_title = str(title or safe_payload.get("title") or safe_payload.get("topic") or "Content Chain").strip()
    summary = str(safe_payload.get("summary") or "").strip() or "Generated by the Growth Content Skill Graph worker."
    replacements = {
        "{{TITLE}}": artifact_title,
        "{{CONTENT_BRIEF}}": _format_content_brief(safe_payload),
        "{{PLATFORM_OUTPUTS}}": _format_platform_outputs(safe_payload),
        "{{SIMULATION}}": _format_simulation(safe_payload),
        "{{LITMUS_TESTS}}": _format_litmus_tests(safe_payload),
        "{{SHIP_SEQUENCE}}": _format_ship_sequence(safe_payload),
        "{{FOOTER}}": (
            f"*{summary} Generated by the Growth Content Skill Graph. "
            "Review platform copy, source references, and IP guardrails before publishing.*"
        ),
    }
    rendered = _read_markdown_template()
    for placeholder, value in replacements.items():
        rendered = rendered.replace(placeholder, value)
    return rendered.strip() + "\n"


def build_content_chain_markdown_artifact(
    payload: dict[str, Any],
    *,
    title: str | None = None,
    identifier: str | None = None,
) -> dict[str, str]:
    safe_payload = dict(payload or {})
    artifact_title = str(title or safe_payload.get("title") or safe_payload.get("topic") or "Content Chain").strip()
    base_identifier = str(identifier or "").strip() or f"growth-content-chain-{_slugify_identifier(artifact_title)}"
    return {
        "id": base_identifier,
        "identifier": base_identifier,
        "title": artifact_title,
        "type": CONTENT_CHAIN_MARKDOWN_MIME,
        "content": render_content_chain_markdown(safe_payload, title=artifact_title),
    }


def build_content_chain_prompt(
    *,
    topic: str,
    platforms: list[str],
    angle: str | None = None,
    audience: str | None = None,
    anchor: str | None = None,
    source_title: str | None = None,
    source_url: str | None = None,
    source_material: str | None = None,
    additional_context: str | None = None,
) -> tuple[str, str]:
    skill_context = build_content_skill_context(platforms)
    source_block = {
        "topic": topic,
        "angle": angle or "",
        "audience": audience or "builders and AI-native operators",
        "anchor": anchor or "Adaptive intelligence, Adapter Flywheel, adaptive execution runtime",
        "source_title": source_title or "",
        "source_url": source_url or "",
        "source_material": _safe_text(source_material, limit=9000),
        "additional_context": _safe_text(additional_context, limit=4000),
        "platforms": platforms,
    }
    system_prompt = (
        "You are the Stimulir Content Skill Graph worker. Use the supplied markdown skill graph as the "
        "operating spec. Generate platform-native content, not reformatted clones. Return strict JSON only."
    )
    prompt = f"""
<content_skill_graph>
{skill_context}
</content_skill_graph>

<content_request>
{json.dumps(source_block, indent=2)}
</content_request>

Create a multi-platform content chain for Stimulir.

Rules:
- Treat `newsletter` as the Substack/newsletter channel.
- Write one publishable draft per requested platform.
- Preserve the founder/operator voice from the graph.
- Make `body` the full publishable platform draft, not a summary.
- Use `notes` for hook formula, scheduling rationale, and platform-specific operator notes.
- Use `asset_suggestion`, `expected_response`, `risks`, and `reuse_notes` so the final Markdown artifact can match the sample content-chain package style.
- Keep public copy clear of unreleased proprietary implementation names unless the graph marks them as public.
- Favor the public phrases "Adapter Flywheel", "adaptive execution runtime", "Stimulir runtime", and "Continuous Context".
- Use Sara Hooker's scaling critique only as context when it is supplied by the request; do not fabricate citations or quotes.
- Return only a JSON object with this shape:
{{
  "skill_id": "{CONTENT_CHAIN_SKILL_ID}",
  "topic": "...",
  "angle": "...",
  "audience": "...",
  "anchor": "...",
  "summary": "...",
  "run_order": ["x", "linkedin"],
  "guardrails": ["..."],
  "platform_outputs": [
    {{
      "platform": "x",
      "title": "...",
      "format": "thread|post|newsletter|video_outline|carousel|short_video|community_post",
      "hook": "...",
      "body": "...",
      "cta": "...",
      "best_time": "...",
      "notes": "...",
      "asset_suggestion": "..."
    }}
  ],
  "simulation": {{
    "primary_audience": "...",
    "expected_response": "...",
    "risks": ["..."],
    "reuse_plan": ["..."]
  }}
}}
""".strip()
    return system_prompt, prompt


def build_platform_output_prompt(
    *,
    topic: str,
    platform: str,
    angle: str | None = None,
    audience: str | None = None,
    anchor: str | None = None,
    source_title: str | None = None,
    source_url: str | None = None,
    source_material: str | None = None,
    additional_context: str | None = None,
) -> tuple[str, str]:
    skill_context = build_content_skill_context([platform])
    source_block = {
        "topic": topic,
        "platform": platform,
        "format": _PLATFORM_FORMATS.get(platform, "post"),
        "angle": angle or "",
        "audience": audience or "builders and AI-native operators",
        "anchor": anchor or "Adaptive intelligence, Adapter Flywheel, adaptive execution runtime",
        "source_title": source_title or "",
        "source_url": source_url or "",
        "source_material": _safe_text(source_material, limit=5000),
        "additional_context": _safe_text(additional_context, limit=2500),
    }
    system_prompt = (
        "You are the Stimulir Content Skill Graph worker. Generate exactly one platform-native "
        "draft using the supplied markdown nodes. Return strict JSON only."
    )
    prompt = f"""
<content_skill_graph>
{skill_context}
</content_skill_graph>

<content_request>
{json.dumps(source_block, indent=2)}
</content_request>

Create the `{platform}` output for this Stimulir content chain.

Rules:
- Write platform-native copy, not a shortened clone.
- Make `body` the full publishable draft for this platform, not a summary.
- Use `notes` for hook formula, scheduling rationale, and platform-specific operator notes.
- Use `asset_suggestion`, `expected_response`, `risks`, and `reuse_notes` for the final Markdown artifact package.
- Preserve the founder/operator voice from the graph.
- Treat `newsletter` as the Substack/newsletter channel.
- Use Sara Hooker's scaling critique only as context when supplied; do not fabricate citations or quotes.
- Keep public copy clear of unreleased proprietary implementation names unless the graph marks them as public.
- Return only a JSON object with this shape:
{{
  "platform": "{platform}",
  "title": "...",
  "format": "{_PLATFORM_FORMATS.get(platform, "post")}",
  "hook": "...",
  "body": "...",
  "cta": "...",
  "best_time": "...",
  "notes": "...",
  "asset_suggestion": "...",
  "expected_response": "...",
  "risks": ["..."],
  "reuse_notes": ["..."]
}}
""".strip()
    return system_prompt, prompt


def _parse_model_json(content: Any) -> dict[str, Any]:
    if isinstance(content, dict):
        return content
    if not isinstance(content, str):
        return {"raw_output": content}
    try:
        parsed = json.loads(content)
        return parsed if isinstance(parsed, dict) else {"raw_output": parsed}
    except json.JSONDecodeError:
        match = re.search(r"\{[\s\S]*\}", content)
        if match:
            try:
                parsed = json.loads(match.group(0))
                return parsed if isinstance(parsed, dict) else {"raw_output": parsed}
            except json.JSONDecodeError:
                pass
    return {"raw_output": content}


async def _generate_platform_output(
    *,
    client: GrowthLLMClient,
    topic: str,
    platform: str,
    angle: str | None,
    audience: str | None,
    anchor: str | None,
    source_title: str | None,
    source_url: str | None,
    source_material: str | None,
    additional_context: str | None,
) -> dict[str, Any]:
    system_prompt, prompt = build_platform_output_prompt(
        topic=topic,
        platform=platform,
        angle=angle,
        audience=audience,
        anchor=anchor,
        source_title=source_title,
        source_url=source_url,
        source_material=source_material,
        additional_context=additional_context,
    )
    timeout_seconds = max(
        30,
        int(getattr(settings, "GROWTH_CONTENT_CHAIN_PLATFORM_TIMEOUT_SECONDS", 300) or 300),
    )
    try:
        response = await asyncio.wait_for(
            client.generate(
                prompt=prompt,
                system_prompt=system_prompt,
                temperature=0.65,
                max_tokens=_PLATFORM_MAX_TOKENS.get(platform, 2800),
                response_format="json",
                metadata={
                    "skill_id": CONTENT_CHAIN_SKILL_ID,
                    "artifact_type": CONTENT_CHAIN_ARTIFACT_TYPE,
                    "ops_domain": "growth_ops",
                    "platform": platform,
                },
            ),
            timeout=float(timeout_seconds),
        )
    except asyncio.TimeoutError as exc:
        raise ContentChainGenerationError(
            f"{platform} generation timed out after {timeout_seconds}s"
        ) from exc
    if not response.get("success"):
        message = str(response.get("message") or response.get("error") or f"{platform} generation failed").strip()
        raise ContentChainGenerationError(message)
    parsed = _parse_model_json(response.get("content"))
    parsed["platform"] = _normalize_platform_name(parsed.get("platform")) or platform
    parsed.setdefault("format", _PLATFORM_FORMATS.get(platform, "post"))
    parsed["_model"] = {
        "provider": response.get("provider"),
        "model": response.get("model"),
        "usage": response.get("usage"),
        "latency_ms": response.get("latency_ms"),
    }
    return parsed


def _build_chain_payload_from_platform_outputs(
    *,
    topic: str,
    platforms: list[str],
    platform_outputs: list[dict[str, Any]],
    angle: str | None,
    audience: str | None,
    anchor: str | None,
    simulate: bool,
) -> dict[str, Any]:
    output_by_platform = {
        str(output.get("platform") or "").strip(): output
        for output in platform_outputs
        if isinstance(output, dict)
    }
    ordered_outputs = [
        output_by_platform[platform]
        for platform in platforms
        if platform in output_by_platform
    ]
    risk_items: list[str] = []
    reuse_items: list[str] = []
    expected_responses: list[str] = []
    for output in ordered_outputs:
        expected = str(output.get("expected_response") or "").strip()
        if expected:
            expected_responses.append(f"{output.get('platform')}: {expected}")
        raw_risks = output.get("risks") if isinstance(output.get("risks"), list) else []
        risk_items.extend(str(item).strip() for item in raw_risks if str(item).strip())
        raw_reuse = output.get("reuse_notes") if isinstance(output.get("reuse_notes"), list) else []
        reuse_items.extend(str(item).strip() for item in raw_reuse if str(item).strip())

    simulation = {}
    if simulate:
        simulation = {
            "primary_audience": audience or "builders and AI-native operators",
            "expected_response": " ".join(expected_responses[:4])
            or "Expect strongest resonance from AI builders and operators who are skeptical of compute-only scaling narratives.",
            "risks": list(dict.fromkeys(risk_items))[:6],
            "reuse_plan": list(dict.fromkeys(reuse_items))[:8]
            or [
                "Lead with the sharpest X/Threads hook, expand the causal argument on LinkedIn, and use the newsletter for the full thesis.",
                "Turn the YouTube outline into clips for TikTok and Instagram after the long-form post proves the strongest framing.",
            ],
        }

    return {
        "skill_id": CONTENT_CHAIN_SKILL_ID,
        "topic": topic,
        "angle": angle or "",
        "audience": audience or "builders and AI-native operators",
        "anchor": anchor or "Adaptive intelligence, Adapter Flywheel, adaptive execution runtime",
        "summary": f"Generated {len(ordered_outputs)} platform-native draft(s) from the Content Skill Graph.",
        "run_order": platforms,
        "guardrails": [
            "Do not fabricate quotes or citations from source material.",
            "Keep unreleased implementation details out of public copy.",
        ],
        "platform_outputs": ordered_outputs,
        "simulation": simulation,
    }


def _platform_output_map(raw_outputs: Any) -> dict[str, dict[str, Any]]:
    mapped: dict[str, dict[str, Any]] = {}
    if isinstance(raw_outputs, dict):
        iterable = raw_outputs.items()
        for raw_platform, raw_payload in iterable:
            platform = _normalize_platform_name(raw_platform)
            if not platform:
                continue
            if isinstance(raw_payload, dict):
                mapped[platform] = {"platform": platform, **raw_payload}
            else:
                mapped[platform] = {"platform": platform, "body": str(raw_payload or "").strip()}
        return mapped
    if isinstance(raw_outputs, list):
        for raw_payload in raw_outputs:
            if not isinstance(raw_payload, dict):
                continue
            platform = _normalize_platform_name(raw_payload.get("platform"))
            if not platform:
                continue
            mapped[platform] = {"platform": platform, **raw_payload}
    return mapped


def normalize_content_chain_payload(
    raw_payload: dict[str, Any],
    *,
    topic: str,
    platforms: list[str],
    request_metadata: dict[str, Any],
    model_metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    raw_outputs = (
        raw_payload.get("platform_outputs")
        or raw_payload.get("platformOutputs")
        or raw_payload.get("outputs")
        or {}
    )
    output_by_platform = _platform_output_map(raw_outputs)
    platform_outputs: list[dict[str, Any]] = []
    for platform in platforms:
        payload = dict(output_by_platform.get(platform) or {})
        platform_outputs.append(
            {
                "platform": platform,
                "title": str(payload.get("title") or payload.get("headline") or platform.replace("_", " ").title()).strip(),
                "format": str(payload.get("format") or "").strip(),
                "hook": str(payload.get("hook") or "").strip(),
                "body": str(payload.get("body") or payload.get("content") or "").strip(),
                "cta": str(payload.get("cta") or "").strip(),
                "best_time": str(payload.get("best_time") or payload.get("bestTime") or "").strip(),
                "notes": str(payload.get("notes") or "").strip(),
                "asset_suggestion": str(payload.get("asset_suggestion") or payload.get("assetSuggestion") or "").strip(),
                "expected_response": str(payload.get("expected_response") or payload.get("expectedResponse") or "").strip(),
                "risks": _clean_text_list(payload.get("risks")),
                "reuse_notes": _clean_text_list(payload.get("reuse_notes") or payload.get("reuseNotes")),
            }
        )

    guardrails = raw_payload.get("guardrails") if isinstance(raw_payload.get("guardrails"), list) else []
    run_order = normalize_content_platforms(raw_payload.get("run_order") or raw_payload.get("runOrder") or platforms)
    simulation = raw_payload.get("simulation") if isinstance(raw_payload.get("simulation"), dict) else {}

    return {
        "skill_id": CONTENT_CHAIN_SKILL_ID,
        "artifact_type": CONTENT_CHAIN_ARTIFACT_TYPE,
        "version": "1.0",
        "topic": str(raw_payload.get("topic") or topic).strip(),
        "angle": str(raw_payload.get("angle") or request_metadata.get("angle") or "").strip(),
        "audience": str(raw_payload.get("audience") or request_metadata.get("audience") or "").strip(),
        "anchor": str(raw_payload.get("anchor") or request_metadata.get("anchor") or "").strip(),
        "summary": str(raw_payload.get("summary") or "").strip(),
        "platforms": platforms,
        "run_order": [platform for platform in run_order if platform in platforms],
        "platform_outputs": platform_outputs,
        "simulation": simulation,
        "guardrails": [str(item).strip() for item in guardrails if str(item).strip()],
        "source": {
            "title": str(request_metadata.get("source_title") or "").strip(),
            "url": str(request_metadata.get("source_url") or "").strip(),
        },
        "model": model_metadata or {},
    }


async def generate_content_chain_artifact(
    *,
    topic: str,
    platforms: Any = None,
    angle: str | None = None,
    audience: str | None = None,
    anchor: str | None = None,
    source_title: str | None = None,
    source_url: str | None = None,
    source_material: str | None = None,
    additional_context: str | None = None,
    simulate: bool = True,
    llm_client: GrowthLLMClient | None = None,
    progress_callback: ContentChainProgressCallback | None = None,
) -> dict[str, Any]:
    normalized_topic = str(topic or "").strip()
    if not normalized_topic:
        raise ContentChainGenerationError("topic is required")
    normalized_platforms = normalize_content_platforms(platforms)
    request_metadata = {
        "angle": angle,
        "audience": audience,
        "anchor": anchor,
        "source_title": source_title,
        "source_url": source_url,
    }
    client = llm_client or GrowthLLMClient()
    max_concurrency = max(1, int(getattr(settings, "GROWTH_CONTENT_CHAIN_MAX_CONCURRENCY", 2) or 2))
    semaphore = asyncio.Semaphore(max_concurrency)
    progress_lock = asyncio.Lock()
    completed_platforms: list[str] = []
    failed_platforms: list[str] = []

    async def _emit_progress(payload: dict[str, Any]) -> None:
        if progress_callback is None:
            return
        async with progress_lock:
            await progress_callback(payload)

    async def _bounded_generate(platform: str) -> dict[str, Any]:
        async with semaphore:
            await _emit_progress(
                {
                    "phase": "generating_content",
                    "status_text": f"Generating {platform} draft",
                    "current_platform": platform,
                    "platform_count": len(normalized_platforms),
                    "completed_platforms": list(completed_platforms),
                    "failed_platforms": list(failed_platforms),
                }
            )
            try:
                output = await _generate_platform_output(
                    client=client,
                    topic=normalized_topic,
                    platform=platform,
                    angle=angle,
                    audience=audience,
                    anchor=anchor,
                    source_title=source_title,
                    source_url=source_url,
                    source_material=source_material,
                    additional_context=additional_context,
                )
            except Exception:
                failed_platforms.append(platform)
                await _emit_progress(
                    {
                        "phase": "generating_content",
                        "status_text": f"{platform} draft failed",
                        "current_platform": platform,
                        "platform_count": len(normalized_platforms),
                        "completed_platforms": list(completed_platforms),
                        "failed_platforms": list(failed_platforms),
                    }
                )
                raise
            completed_platforms.append(platform)
            await _emit_progress(
                {
                    "phase": "generating_content",
                    "status_text": f"Generated {len(completed_platforms)}/{len(normalized_platforms)} platform draft(s)",
                    "current_platform": platform,
                    "platform_count": len(normalized_platforms),
                    "completed_platforms": list(completed_platforms),
                    "failed_platforms": list(failed_platforms),
                }
            )
            return output

    platform_outputs = await asyncio.gather(
        *(_bounded_generate(platform) for platform in normalized_platforms)
    )
    parsed = _build_chain_payload_from_platform_outputs(
        topic=normalized_topic,
        platforms=normalized_platforms,
        platform_outputs=platform_outputs,
        angle=angle,
        audience=audience,
        anchor=anchor,
        simulate=simulate,
    )
    model_runs = {
        str(output.get("platform") or ""): output.get("_model")
        for output in platform_outputs
        if isinstance(output, dict) and output.get("_model")
    }
    return normalize_content_chain_payload(
        parsed,
        topic=normalized_topic,
        platforms=normalized_platforms,
        request_metadata=request_metadata,
        model_metadata={
            "runs": model_runs,
            "max_concurrency": max_concurrency,
        },
    )
