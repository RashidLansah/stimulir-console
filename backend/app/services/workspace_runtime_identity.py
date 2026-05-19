from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, Iterable, Optional, cast

from app.services.coding_runtime_contract import ChatMode, CodingIntent


_REPO_ANALYSIS_PATTERNS = (
    re.compile(r"\b(read|inspect|analy[sz]e|trace|debug|walk\s+through|explain)\b.*\b(repo|repository|codebase|code|source|pipeline|component|file|files)\b", re.IGNORECASE),
    re.compile(r"\b(by file|code path|root cause by file|trace .* code path|read the .* pipeline)\b", re.IGNORECASE),
    re.compile(r"\b(fix|patch|implement|refactor|edit|modify)\b.*\b(bug|issue|component|file|tests?|typecheck|pipeline|renderer|hook)\b", re.IGNORECASE),
    re.compile(r"\b(run|execute)\b.*\b(test|tests|typecheck|lint|pytest|vitest|tsc)\b", re.IGNORECASE),
)

_DIRECT_CODING_TERMS = {
    "repo",
    "repository",
    "codebase",
    "code path",
    "source file",
    "source files",
    "patch this",
    "fix this bug",
    "run tests",
    "typecheck",
    "work on this",
    "work on this task",
    "trace the pipeline",
    "explain by file",
    "read the context studio chat pipeline",
}

_FILE_PATH_HINT_PATTERN = re.compile(
    r"(^|[\s`'\"/(])[\w./-]+\.(md|tsx|ts|js|jsx|py|rs|go|json|ya?ml|toml|css|html)\b",
    re.IGNORECASE,
)

_CONNECTOR_PATTERNS = (
    re.compile(
        r"\b(mcp|connector|integrations?|github|linear|notion|slack|jira|gmail)\b|\bgoogle\s+(workspace|calendar|docs|sheets)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(connect|use|query|read|sync|inspect|check|status|reconnect)\b.*\b(github|linear|notion|jira|slack|gmail)\b"
        r"|\b(connect|use|query|read|sync|inspect|check|status|reconnect)\b.*\bgoogle\s+(workspace|calendar|docs|sheets)\b",
        re.IGNORECASE,
    ),
)

_GIT_DELIVERY_PATTERNS = (
    re.compile(r"\b(commit|push|branch|pr|pull request|publish|ship|release)\b", re.IGNORECASE),
    re.compile(r"\b(diff|review|compare)\b.*\b(commit|branch|pr|pull request)\b", re.IGNORECASE),
)

_WORKSPACE_GIT_ACTION_PATTERNS = (
    re.compile(r"\b(commit|push|stage|stash|rebase|amend)\b", re.IGNORECASE),
    re.compile(r"\b(open|create|raise)\b.*\b(pr|pull request|branch)\b", re.IGNORECASE),
    re.compile(r"\b(show|prepare)\b.*\b(diff|commit|pr|pull request)\b", re.IGNORECASE),
)

_TEST_VERIFY_PATTERNS = (
    re.compile(r"\b(run|execute|fix)\b.*\b(test|tests|pytest|vitest|typecheck|lint|tsc)\b", re.IGNORECASE),
    re.compile(r"\b(test|tests|verify|verification|regression)\b", re.IGNORECASE),
)

_REFACTOR_PATTERNS = (
    re.compile(r"\brefactor\b", re.IGNORECASE),
    re.compile(r"\b(clean up|cleanup|simplify|reshape|restructure)\b.*\b(code|component|module|hook|service)\b", re.IGNORECASE),
)

_REVIEW_PATTERNS = (
    re.compile(r"\b(review|diff|compare)\b", re.IGNORECASE),
    re.compile(r"\b(root cause by file|explain by file|trace .* code path)\b", re.IGNORECASE),
)

_IMPLEMENTATION_PATTERNS = (
    re.compile(r"\b(implement|build|add|wire|integrate|patch|fix)\b", re.IGNORECASE),
    re.compile(r"\b(create|update)\b.*\b(component|hook|service|endpoint|route|test)\b", re.IGNORECASE),
    re.compile(r"\b(start|continue)\b.*\b(cod(?:e|ing)|implement(?:ing)?|building)\b", re.IGNORECASE),
    re.compile(r"\bwork on this(?:\s+(task|ticket|issue))?\b", re.IGNORECASE),
    re.compile(r"\bwork on\b.*\b(task|ticket|issue|linear)\b", re.IGNORECASE),
)

_EXPLICIT_IMPLEMENTATION_PATTERNS = (
    re.compile(r"\b(implement|build|add|wire|integrate|patch|modify|update|edit)\b", re.IGNORECASE),
    re.compile(r"\b(create|update)\b.*\b(component|hook|service|endpoint|route|test)\b", re.IGNORECASE),
    re.compile(r"\b(start|continue)\b.*\b(cod(?:e|ing)|implement(?:ing)?|building)\b", re.IGNORECASE),
    re.compile(r"\bwork on this(?:\s+(task|ticket|issue))?\b", re.IGNORECASE),
    re.compile(r"\bwork on\b.*\b(task|ticket|issue|linear)\b", re.IGNORECASE),
)

_ROOT_CAUSE_PATTERNS = (
    re.compile(r"\b(root cause|debug|diagnose|trace|why\b|inspect|analy[sz]e|walk through)\b", re.IGNORECASE),
    re.compile(r"\b(read|explain)\b.*\b(file|files|pipeline|renderer|hook|service|code path)\b", re.IGNORECASE),
)

_REPO_ORIENTATION_PATTERNS = (
    re.compile(r"\b(repo|repository|codebase|workspace|project)\b", re.IGNORECASE),
    re.compile(r"\b(show|inspect|list|orient)\b.*\b(root|top[- ]level|directories|structure)\b", re.IGNORECASE),
)

_WORKSPACE_SKILLS_DIR = Path(__file__).resolve().parent.parent.parent / "skills"
_DEVELOPER_WORKER_RUNTIME_SKILL_ID = "developer_worker_runtime"
_ENGINEERING_ADVISORY_SKILL_IDS = frozenset(
    {
        "ai_pricing_analysis",
        "hybrie_multimodal_integration",
        "hybrie_usage_economics_calculator",
    }
)
_ENGINEERING_SCRIPT_BACKED_SKILL_IDS = frozenset({"ai_pricing_analysis"})

_DEFAULT_WORKSPACE_CODING_PROMPT_PACKS: dict[CodingIntent, str] = {
    "repo_orientation": (
        "- Start by orienting yourself in the repository before drawing conclusions.\n"
        "- Identify the relevant top-level directories, entry points, and code owners implied by structure.\n"
        "- Summarize the concrete files and folders that matter first, then drill into implementation details.\n"
        "- Prefer commands and file references that establish the repo shape quickly."
    ),
    "root_cause_analysis": (
        "- Trace the execution path that explains the bug or behavior.\n"
        "- Identify the exact file, symbol, branch, or state transition that causes the issue.\n"
        "- Distinguish confirmed evidence from inference.\n"
        "- End with the smallest credible fix or next inspection step."
    ),
    "implementation": (
        "- Implement the requested change with minimal scope and repo-native conventions.\n"
        "- Prefer the smallest coherent edit set over speculative refactors.\n"
        "- Call out any prerequisite files, types, or tests that must move with the implementation.\n"
        "- Verify the change with the narrowest relevant command set."
    ),
    "refactor": (
        "- Improve structure while preserving behavior.\n"
        "- Separate cleanup from functional change; do not smuggle in product behavior changes.\n"
        "- Explain what duplication, coupling, or complexity is being reduced.\n"
        "- Verify no behavioral regression with focused checks."
    ),
    "test_and_verify": (
        "- Focus on reproducing, testing, and verification quality.\n"
        "- Run the most targeted tests, typechecks, or lint commands first.\n"
        "- Report what passed, what failed, and what remains unverified.\n"
        "- If a test cannot be run, say exactly why."
    ),
    "review_and_diff": (
        "- Review with a code-review mindset: bugs, regressions, missing tests, and risky assumptions first.\n"
        "- Ground comments in specific files and code paths.\n"
        "- Keep summaries secondary to findings.\n"
        "- If there are no findings, say so explicitly and mention residual risk."
    ),
    "git_delivery": (
        "- Treat delivery tasks as repo change management work.\n"
        "- Keep track of branch, diff scope, and verification before describing readiness.\n"
        "- Prefer intentional commits and clearly scoped change summaries.\n"
        "- If the request references a Linear issue key like `STM-12`, derive branch and PR naming from that key.\n"
        "- Prefer branch names like `stm-12-short-slug`; do not invent agent-prefixed branches such as `codex/...` unless explicitly requested.\n"
        "- Keep the issue key in the PR title/body so Linear tracking remains intact.\n"
        "- Flag anything that is not ready to ship."
    ),
    "connector_use": (
        "- Use connected MCPs, integrations, or external tools only when they materially help the coding task.\n"
        "- Be explicit about which connector data was consulted and why.\n"
        "- Do not replace repo inspection with connector summaries when the answer depends on local code.\n"
        "- Preserve workspace context while bringing external evidence in."
    ),
}


def looks_like_engineering_workspace_prompt(user_message: str) -> bool:
    text = str(user_message or "").strip()
    if not text:
        return False

    normalized = re.sub(r"\s+", " ", text.lower())
    if any(term in normalized for term in _DIRECT_CODING_TERMS):
        return True

    if any(pattern.search(text) for pattern in _REPO_ANALYSIS_PATTERNS):
        return True

    has_file_hint = bool(_FILE_PATH_HINT_PATTERN.search(text))
    has_connector = any(pattern.search(text) for pattern in _CONNECTOR_PATTERNS)
    has_git_delivery = any(pattern.search(text) for pattern in _GIT_DELIVERY_PATTERNS)
    has_workspace_git_action = any(pattern.search(text) for pattern in _WORKSPACE_GIT_ACTION_PATTERNS)
    has_implementation = any(pattern.search(text) for pattern in _IMPLEMENTATION_PATTERNS)
    has_test_verify = any(pattern.search(text) for pattern in _TEST_VERIFY_PATTERNS)
    has_review = any(pattern.search(text) for pattern in _REVIEW_PATTERNS)

    if has_workspace_git_action:
        return True
    if has_file_hint and (has_implementation or has_git_delivery or has_test_verify or has_review):
        return True
    if has_git_delivery and (has_implementation or has_file_hint or has_test_verify):
        return True
    if has_connector and (has_implementation or has_git_delivery or has_file_hint):
        return True

    return False


def resolve_engineering_chat_mode(
    user_message: str,
    *,
    explicit_mode: Optional[str] = None,
) -> ChatMode:
    raw_mode = str(explicit_mode or "").strip().lower()
    if raw_mode in {"ops", "workspace"}:
        return cast(ChatMode, raw_mode)
    if looks_like_engineering_workspace_prompt(user_message):
        return "workspace"
    return "ops"


def infer_engineering_coding_intent(user_message: str) -> CodingIntent:
    text = str(user_message or "").strip()
    if not text:
        return "repo_orientation"
    has_git_delivery = any(pattern.search(text) for pattern in _GIT_DELIVERY_PATTERNS)
    has_test_verify = any(pattern.search(text) for pattern in _TEST_VERIFY_PATTERNS)
    has_refactor = any(pattern.search(text) for pattern in _REFACTOR_PATTERNS)
    has_implementation = any(pattern.search(text) for pattern in _IMPLEMENTATION_PATTERNS)
    has_explicit_implementation = any(
        pattern.search(text) for pattern in _EXPLICIT_IMPLEMENTATION_PATTERNS
    )
    has_review = any(pattern.search(text) for pattern in _REVIEW_PATTERNS)
    has_repo_orientation = any(pattern.search(text) for pattern in _REPO_ORIENTATION_PATTERNS)
    has_root_cause = any(pattern.search(text) for pattern in _ROOT_CAUSE_PATTERNS)
    has_connector = any(pattern.search(text) for pattern in _CONNECTOR_PATTERNS)
    has_file_hint = bool(_FILE_PATH_HINT_PATTERN.search(text))

    if has_connector and not any(
        (
            has_git_delivery,
            has_test_verify,
            has_refactor,
            has_implementation,
            has_explicit_implementation,
            has_review,
            has_file_hint,
            has_root_cause,
        )
    ):
        return "connector_use"

    if has_git_delivery:
        if has_implementation or has_file_hint:
            return "implementation"
        if has_test_verify:
            return "test_and_verify"
        if has_refactor:
            return "refactor"
        if has_review:
            return "review_and_diff"
        if has_repo_orientation:
            return "repo_orientation"
        if has_root_cause:
            return "root_cause_analysis"
        if has_connector:
            return "connector_use"
        return "git_delivery"
    if has_test_verify:
        if has_explicit_implementation or (has_implementation and has_file_hint):
            return "implementation"
        return "test_and_verify"
    if has_refactor:
        return "refactor"
    if has_implementation:
        return "implementation"
    if has_review:
        return "review_and_diff"
    if has_repo_orientation:
        return "repo_orientation"
    if has_root_cause:
        return "root_cause_analysis"
    if has_connector:
        return "connector_use"
    return "root_cause_analysis"


def _load_workspace_prompt_pack(intent: CodingIntent) -> str:
    skill_md_path = _WORKSPACE_SKILLS_DIR / intent / "SKILL.md"
    if skill_md_path.exists():
        text = skill_md_path.read_text(encoding="utf-8").strip()
        if text:
            return text
    return _DEFAULT_WORKSPACE_CODING_PROMPT_PACKS[intent]


def _load_developer_worker_runtime_pack() -> str:
    skill_md_path = _WORKSPACE_SKILLS_DIR / _DEVELOPER_WORKER_RUNTIME_SKILL_ID / "SKILL.md"
    if skill_md_path.exists():
        text = skill_md_path.read_text(encoding="utf-8").strip()
        if text:
            return text
    return (
        "# Developer Worker Runtime\n\n"
        "- Use TodoWrite first, execute with file/search/command tools, checkpoint progress, verify changes, and finish with STATUS: completed, STATUS: blocked, or STATUS: failed.\n"
        "- Do not fabricate tool output or claim delivery without successful git/GitHub tool evidence."
    )


def build_workspace_coding_prompt_pack(coding_intent: CodingIntent | None) -> str:
    resolved_intent: CodingIntent = coding_intent or "root_cause_analysis"
    if resolved_intent not in _DEFAULT_WORKSPACE_CODING_PROMPT_PACKS:
        resolved_intent = "root_cause_analysis"
    runtime_body = _load_developer_worker_runtime_pack()
    body = _load_workspace_prompt_pack(resolved_intent)
    return (
        f"<workspace_prompt_pack name=\"{_DEVELOPER_WORKER_RUNTIME_SKILL_ID}\">\n"
        f"{runtime_body}\n"
        "</workspace_prompt_pack>\n\n"
        f"<workspace_prompt_pack name=\"{resolved_intent}\">\n{body}\n</workspace_prompt_pack>"
    )


def is_engineering_advisory_skill(skill_meta: Dict[str, Any] | None) -> bool:
    if not isinstance(skill_meta, dict):
        return False
    skill_id = str(skill_meta.get("skill_id") or skill_meta.get("id") or "").strip()
    output_format = str(skill_meta.get("output_format") or "").strip().lower()
    return skill_id in _ENGINEERING_ADVISORY_SKILL_IDS and output_format == "prose"


def build_artifact_emitting_skill_runtime_contract(
    skill_meta: Dict[str, Any] | None,
    *,
    domain: str,
) -> str:
    """Skill contract for finance/growth/legal turns running through code-runtime.

    Engineering's contract tells Pi to behave as an advisory responder for
    coding tasks. Finance/growth/legal skills need a different shape — they
    emit grid/workbook/lead/contract artifacts as inline ``<antartifact>``
    markup that the frontend parser turns into editable surfaces. Without
    this contract Pi defaults to its coding-agent persona and writes files
    or runs shell tools instead of emitting artifact JSON, which is why
    grid + workbook edits stopped working through Pi.
    """
    if not isinstance(skill_meta, dict):
        return ""
    skill_id = str(skill_meta.get("skill_id") or skill_meta.get("id") or "").strip()
    skill_name = str(
        skill_meta.get("skill_name") or skill_meta.get("name") or skill_id or f"{domain.title()} skill"
    ).strip()
    output_format = str(skill_meta.get("output_format") or "").strip().lower()
    primary_capability = str(
        skill_meta.get("primary_capability") or skill_meta.get("primaryCapability") or ""
    ).strip()
    capability_line = (
        f"- The skill declares `primary_capability = {primary_capability}`. If live data is required, emit the matching capability tool intent; otherwise answer directly with the artifact.\n"
        if primary_capability
        else "- If a Stimulir capability is required for live data, emit the capability tool intent; otherwise answer directly with the artifact and prose.\n"
    )
    output_format_line = (
        f"- Skill output format hint: `{output_format}`.\n" if output_format else ""
    )
    return (
        "<workspace_skill_contract>\n"
        f"Active {domain.title()} skill: `{skill_name}` (`{skill_id}`).\n"
        "- This is a skill-response task running through code-runtime, not a repository implementation task.\n"
        "- Use the active SKILL.md instructions injected in the system prompt as the source of truth for structure and content.\n"
        "- Do NOT run bash/shell commands, list/read/write workspace files, inspect git, or probe `/workspace` unless the user explicitly asks for repo/file/command evidence.\n"
        "- For structured artifacts (workbooks, sheet grids, tables, financial models, leads, contracts, signals, plans), emit `<antartifact identifier='...' type='application/json' title='...'>...</antartifact>` markup containing the artifact JSON directly in your assistant reply. Do NOT save artifact JSON as a file in /workspace.\n"
        "- For grid/workbook JSON artifacts, set `capabilities.editable = true`, `capabilities.sortable = true`, and `capabilities.filterable = true` so the user can edit cells in the UI.\n"
        "- Include computed preview `value` fields for every formula cell so workbooks render before export and recalculate after edits.\n"
        f"{output_format_line}"
        f"{capability_line}"
        "- End with visible assistant prose that summarizes the artifact (one or two short paragraphs). Do not finish with only hidden reasoning, tool calls, or an empty Agent OS turn.\n"
        "- If the next user message contains a `<choreo_retry_hint>` block, treat it as authoritative feedback from the Choreo verifier on your previous attempt. Read the `failure_mode` and `Authoritative feedback`, fix exactly the failure named (e.g. emit the missing `<antartifact>`, correct the JSON, complete the truncated sentence), and re-emit your full reply. Do not repeat the same failure.\n"
        "</workspace_skill_contract>"
    )


def build_engineering_advisory_skill_runtime_contract(skill_meta: Dict[str, Any] | None) -> str:
    if not is_engineering_advisory_skill(skill_meta):
        return ""
    skill_id = str((skill_meta or {}).get("skill_id") or (skill_meta or {}).get("id") or "").strip()
    skill_name = str(
        (skill_meta or {}).get("skill_name")
        or (skill_meta or {}).get("name")
        or skill_id
        or "Engineering skill"
    ).strip()
    script_backed_rules = ""
    if skill_id in _ENGINEERING_SCRIPT_BACKED_SKILL_IDS:
        script_backed_rules = (
            "- This skill is script-backed. It is permitted to run the bundled Python harness under `backend/skills/ai_pricing_analysis/scripts/` and write requested pricing artifacts.\n"
            "- Prefer `python3 backend/skills/ai_pricing_analysis/scripts/run_analysis.py <workload.json> <output_dir>` after creating or receiving a valid workload JSON.\n"
            "- Do not inspect unrelated repo files or git state unless the user asks for implementation evidence.\n"
        )
    tool_boundary_rule = (
        "- Do NOT run bash/shell commands, list/read/write workspace files, inspect git, or probe `/workspace` unless the user explicitly asks for repo/file/command evidence.\n"
        if skill_id not in _ENGINEERING_SCRIPT_BACKED_SKILL_IDS
        else "- Keep shell/file access scoped to the bundled skill harness, workload JSON, and output artifacts unless the user explicitly asks for broader repo evidence.\n"
    )
    return (
        "<workspace_advisory_skill_contract>\n"
        f"Active Engineering skill: `{skill_name}` (`{skill_id}`).\n"
        "- This is a skill-response task running through code-runtime, not a repository implementation task.\n"
        "- Use the active SKILL.md instructions injected in the system prompt as the source of truth for structure and content.\n"
        f"{tool_boundary_rule}"
        f"{script_backed_rules}"
        "- For HybrIE planning and economics requests, use the user's supplied assumptions, label any missing assumptions, and provide the requested prose deliverable directly.\n"
        "- If an external Stimulir capability is required for live provider state, emit the capability intent; otherwise answer without tool calls.\n"
        "- End with visible assistant prose. Do not finish with only hidden reasoning, tool calls, or an empty Agent OS turn.\n"
        "</workspace_advisory_skill_contract>"
    )


def resolve_workspace_root(context: Dict[str, Any] | None = None) -> Path:
    ctx = context or {}
    raw = str(ctx.get("sandbox_workspace_path") or "").strip()
    if raw:
        return Path(raw).expanduser()
    return Path(__file__).resolve().parents[3]


def build_workspace_runtime_identity_block(
    *,
    context: Dict[str, Any] | None = None,
    task_descriptor: str = "engineering repo/code task",
    extra_rules: Optional[Iterable[str]] = None,
) -> str:
    workspace_root = resolve_workspace_root(context)
    repo_root = workspace_root
    skills_dir = repo_root / "backend" / "skills"
    alt_skills_dir = repo_root / ".claude" / "skills"
    chat_history_dir = repo_root / ".code-runtime" / "web-chat"

    skill_paths: list[str] = []
    for path in (skills_dir, alt_skills_dir):
        if path.exists():
            skill_paths.append(str(path))

    chat_history_line = (
        f"- If chat run history exists at `{chat_history_dir}`, you may inspect it for prior agent context.\n"
        if chat_history_dir.exists()
        else "- Rely on the supplied session transcript as the primary chat history source.\n"
    )

    scan_lines = _format_scan_lines(skill_paths)

    lines = [
        "<workspace_runtime_identity>",
        f"You are operating in workspace mode for a {task_descriptor}.",
        f"- Workspace root: `{repo_root}`",
        scan_lines.rstrip("\n"),
        "- Use the available coding/runtime tools exposed by the workspace runtime.",
        "- Prefer programmatic tool execution, file inspection, and command-driven verification when those tools can answer the request more reliably or keep intermediate state out of chat context.",
        "- Work the task through to a concrete result when the runtime makes that possible; do not stop at generic advice if execution, analysis, or verification is feasible.",
        "- Use connected MCP/apps/integrations when they are surfaced to the runtime; do not invent tools that are not exposed.",
        chat_history_line.rstrip("\n"),
        "- If the runtime exposes delegation/session tools such as `sessions_spawn`, use them for bounded side investigations; otherwise continue in the current session.",
        "- Ground answers in concrete files, code paths, commands, diffs, and verification steps.",
    ]
    for rule in extra_rules or ():
        text = str(rule or "").strip()
        if not text:
            continue
        lines.append(text if text.startswith("-") else f"- {text}")
    lines.append("</workspace_runtime_identity>")
    return "\n".join(lines)


def _format_scan_lines(skill_paths: Iterable[str]) -> str:
    entries = [f"`{path}`" for path in skill_paths if path]
    if not entries:
        return "- No local skill directories were detected in the workspace root; rely on exposed runtime tools instead.\n"
    if len(entries) == 1:
        return f"- Scan the local skill directory when it is useful: {entries[0]}\n"
    return f"- Scan the local skill directories when they are useful: {', '.join(entries)}\n"
