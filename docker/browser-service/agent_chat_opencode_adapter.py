"""
OpenCode Adapter for Unified Agent Container

Python wrapper for code generation that enables:
- Code generation via Nebius AI Studio API (LangChain)
- Integration with tmux terminal for visible output
- Model selection via Nebius AI models

Available models (via Nebius AI Studio):
- MiniMaxAI/MiniMax-M2.1 (primary, fast & efficient)
- moonshotai/Kimi-K2-Thinking (deep reasoning)
- zai-org/GLM-4.7-FP8 (alternative)

Usage:
    adapter = OpenCodeAdapter(model_key="minimax-m2.1")
    result = await adapter.generate_code("Write a function to calculate factorial", show_in_terminal=True)
"""
import asyncio
import json
import logging
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


# =============================================================================
# CONFIGURATION
# =============================================================================

# Available models via Nebius AI Studio API (api.studio.nebius.com)
# Used by LangChain ChatOpenAI for code generation
NEBIUS_MODELS = {
    "minimax-m2.1": {
        "id": "MiniMaxAI/MiniMax-M2.1",
        "name": "MiniMax M2.1",
    },
    "kimi-k2": {
        "id": "moonshotai/Kimi-K2-Thinking",
        "name": "Kimi K2 Thinking",
    },
    "glm-4.7": {
        "id": "zai-org/GLM-4.7-FP8",
        "name": "GLM 4.7",
    },
}

DEFAULT_MODEL_KEY = "minimax-m2.1"

# =============================================================================
# DATA CLASSES
# =============================================================================

@dataclass
class OpenCodeEvent:
    """Parsed event from OpenCode JSON stream."""
    type: str
    data: Dict[str, Any]
    timestamp: datetime


@dataclass
class OpenCodeResult:
    """Result from OpenCode execution."""
    success: bool
    output: str
    events: List[OpenCodeEvent] = field(default_factory=list)
    error: Optional[str] = None
    model_used: Optional[str] = None
    tokens_used: Optional[int] = None
    duration_ms: Optional[int] = None
    session_id: Optional[str] = None
    generated_code: Optional[str] = None


# =============================================================================
# HELPER FUNCTIONS
# =============================================================================

def get_model_id(model_key: str = None) -> str:
    """Get OpenCode model ID from model key (uses built-in nebius/ provider)."""
    if model_key is None:
        model_key = DEFAULT_MODEL_KEY
    model_info = NEBIUS_MODELS.get(model_key, NEBIUS_MODELS[DEFAULT_MODEL_KEY])
    return model_info["id"]


def get_opencode_env() -> Dict[str, str]:
    """Get environment variables for OpenCode subprocess."""
    env = {
        **os.environ,
        "NO_COLOR": "1",  # Disable ANSI colors for parsing
    }

    # Ensure NEBIUS_API_KEY is passed (OpenCode uses this automatically for nebius/ provider)
    nebius_key = os.getenv("NEBIUS_API_KEY", "")
    if nebius_key:
        env["NEBIUS_API_KEY"] = nebius_key

    return env


# =============================================================================
# OPENCODE ADAPTER
# =============================================================================

class OpenCodeAdapter:
    """
    Adapter for OpenCode CLI.

    Spawns opencode as a subprocess and parses JSON output.
    Integrates with tmux terminal for visible output.
    """

    def __init__(
        self,
        model_key: str = None,
        timeout: float = 120.0,
        working_dir: Optional[str] = None,
    ):
        """
        Initialize OpenCode adapter.

        Args:
            model_key: Model key (kimi-k2, glm-4.5, qwen-coder, llama-3.3, deepseek-v3)
            timeout: Timeout in seconds
            working_dir: Working directory (defaults to /tmp/code-workspace)
        """
        self.model_key = model_key or DEFAULT_MODEL_KEY
        self.model_id = get_model_id(self.model_key)  # Uses built-in nebius/ provider
        self.timeout = timeout
        self.working_dir = working_dir or "/tmp/code-workspace"

        # Find opencode executable
        self._opencode_path = self._find_opencode()

        logger.info(f"OpenCodeAdapter initialized: model={self.model_id}")

    def _find_opencode(self) -> str:
        """Find opencode executable path."""
        opencode_path = shutil.which("opencode")
        if opencode_path:
            return opencode_path

        # Check common locations
        common_paths = [
            "/usr/local/bin/opencode",
            "/usr/bin/opencode",
            os.path.expanduser("~/.npm-global/bin/opencode"),
        ]
        for path in common_paths:
            if os.path.exists(path):
                return path

        raise RuntimeError("OpenCode CLI not found. Install with: npm install -g opencode")

    async def _send_to_tmux(self, text: str, clear: bool = False):
        """Send text to tmux terminal for visible display."""
        try:
            # Check if tmux session exists
            check_result = subprocess.run(
                ["tmux", "has-session", "-t", "code"],
                capture_output=True,
            )
            if check_result.returncode != 0:
                logger.info("tmux session 'code' not found, creating it...")
                # Try to create the session
                create_result = subprocess.run(
                    ["tmux", "new-session", "-d", "-s", "code", "-x", "120", "-y", "30"],
                    capture_output=True,
                )
                if create_result.returncode != 0:
                    logger.warning(f"Failed to create tmux session: {create_result.stderr.decode()}")
                    return
                logger.info("Created tmux session 'code'")

            if clear:
                await self._run_tmux_cmd(["tmux", "send-keys", "-t", "code", "", "C-c"])
                await asyncio.sleep(0.1)
                await self._run_tmux_cmd(["tmux", "send-keys", "-t", "code", "clear", "Enter"])
                await asyncio.sleep(0.1)

            # Send the text as an echo command
            # Escape single quotes for shell
            escaped_text = text.replace("'", "'\"'\"'")
            await self._run_tmux_cmd(["tmux", "send-keys", "-t", "code", f"echo '{escaped_text}'", "Enter"])

        except Exception as e:
            logger.debug(f"Failed to send to tmux: {e}")

    async def _run_tmux_cmd(self, cmd: List[str]):
        """Run a tmux command asynchronously."""
        process = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        await process.communicate()

    async def run(
        self,
        message: str,
        session_id: Optional[str] = None,
        show_in_terminal: bool = False,
    ) -> OpenCodeResult:
        """
        Run OpenCode with a message and return the result.

        Args:
            message: The prompt/message to send
            session_id: Optional session ID to continue
            show_in_terminal: If True, display generation progress in terminal

        Returns:
            OpenCodeResult with output and metadata
        """
        start_time = datetime.now(timezone.utc)
        events: List[OpenCodeEvent] = []
        output_lines: List[str] = []

        # Build command
        cmd = [
            self._opencode_path,
            "run",
            message,
            "--model", self.model_id,
            "--format", "json",
        ]

        if session_id:
            cmd.extend(["--session", session_id])

        logger.info(f"Running OpenCode: {' '.join(cmd[:5])}...")

        # Show generation start in terminal
        if show_in_terminal:
            model_name = NEBIUS_MODELS.get(self.model_key, {}).get("name", self.model_key)
            await self._send_to_tmux(f"# OpenCode Code Generation", clear=True)
            await self._send_to_tmux(f"# Model: {model_name}")
            await self._send_to_tmux(f"# Generating code...")
            await asyncio.sleep(0.1)

        try:
            # Get environment with config
            subprocess_env = get_opencode_env()

            # Create subprocess
            process = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=self.working_dir,
                env=subprocess_env,
            )

            # Read output with timeout
            try:
                stdout, stderr = await asyncio.wait_for(
                    process.communicate(),
                    timeout=self.timeout
                )
            except asyncio.TimeoutError:
                process.kill()
                await process.wait()
                return OpenCodeResult(
                    success=False,
                    output="",
                    events=events,
                    error=f"OpenCode timed out after {self.timeout}s",
                )

            # Parse JSON events from stdout
            stdout_text = stdout.decode("utf-8", errors="replace")
            session_id_found = None
            model_used = None
            tokens_used = None

            for line in stdout_text.strip().split("\n"):
                if not line.strip():
                    continue

                try:
                    event_data = json.loads(line)
                    event = OpenCodeEvent(
                        type=event_data.get("type", "unknown"),
                        data=event_data,
                        timestamp=datetime.now(timezone.utc),
                    )
                    events.append(event)

                    # Extract useful info from events
                    if event.type in ("session.start", "step_start"):
                        session_id_found = event_data.get("sessionID") or event_data.get("properties", {}).get("sessionID")
                    elif event.type == "text":
                        text = event_data.get("part", {}).get("text", "")
                        if text:
                            output_lines.append(text)
                    elif event.type == "message.part.text":
                        text = event_data.get("part", {}).get("text", "")
                        if text:
                            output_lines.append(text)
                    elif event.type == "message.complete":
                        content = event_data.get("message", {}).get("content", [])
                        for part in content:
                            if part.get("type") == "text":
                                output_lines.append(part.get("text", ""))
                    elif event.type == "step_finish":
                        tokens = event_data.get("part", {}).get("tokens", {})
                        if tokens:
                            tokens_used = tokens.get("input", 0) + tokens.get("output", 0)
                    elif event.type == "session.summary":
                        usage = event_data.get("usage", {})
                        tokens_used = usage.get("input", 0) + usage.get("output", 0)
                        model_used = event_data.get("model")

                except json.JSONDecodeError:
                    output_lines.append(line)

            # Check for errors
            if process.returncode != 0:
                stderr_text = stderr.decode("utf-8", errors="replace")
                return OpenCodeResult(
                    success=False,
                    output="\n".join(output_lines),
                    events=events,
                    error=stderr_text or f"OpenCode exited with code {process.returncode}",
                    session_id=session_id_found,
                )

            # Calculate duration
            duration_ms = int((datetime.now(timezone.utc) - start_time).total_seconds() * 1000)

            # Show completion in terminal
            if show_in_terminal and output_lines:
                await self._send_to_tmux(f"# Generation complete ({duration_ms}ms)")
                await self._send_to_tmux("# Generated code:")
                await self._send_to_tmux("echo '---'")

            return OpenCodeResult(
                success=True,
                output="\n".join(output_lines),
                events=events,
                model_used=model_used or self.model_id,
                tokens_used=tokens_used,
                duration_ms=duration_ms,
                session_id=session_id_found,
            )

        except Exception as e:
            logger.exception(f"OpenCode execution failed: {e}")
            return OpenCodeResult(
                success=False,
                output="",
                events=events,
                error=str(e),
            )

    async def generate_code(
        self,
        prompt: str,
        language: str = "python",
        show_in_terminal: bool = False,
        file_content: Optional[str] = None,
        file_name: Optional[str] = None,
    ) -> OpenCodeResult:
        """
        Generate code using OpenCode.

        Args:
            prompt: Natural language description
            language: Target language (python, javascript, shell)
            show_in_terminal: If True, display generation progress in terminal
            file_content: Optional file content to analyze
            file_name: Optional file name for context

        Returns:
            OpenCodeResult with generated code in the output field
        """
        # Build explicit code generation prompt
        # Emphasize that we need actual source code, not the answer

        # Include file content in prompt if provided
        file_context = ""
        if file_content:
            file_label = f"File: {file_name}" if file_name else "Attached File"
            # Truncate very large files (keep first 50KB)
            truncated_content = file_content[:50000]
            if len(file_content) > 50000:
                truncated_content += f"\n\n... [TRUNCATED - file has {len(file_content)} characters total]"
            file_context = f"""
DATA TO ANALYZE:
{file_label}
```
{truncated_content}
```

"""

        full_prompt = f"""<SYSTEM>
You are a code generator that ONLY outputs executable {language} source code.
You NEVER output explanations, descriptions, or natural language.
You ONLY output code that can be directly executed.
</SYSTEM>

STRICT RULES - VIOLATION WILL CAUSE FAILURE:
1. Your ENTIRE response must be valid {language} code - NOTHING ELSE
2. NO explanations, NO descriptions, NO "The code does..." text
3. NO markdown code fences (``` blocks)
4. ALWAYS include print() statements to show results
5. Include necessary imports at the top
6. If analyzing data, embed it as a variable in the code

CORRECT OUTPUT EXAMPLE:
import csv
from io import StringIO

data = \"\"\"
name,value
A,100
B,200
\"\"\"
rows = list(csv.DictReader(StringIO(data)))
total = sum(int(r['value']) for r in rows)
print(f"Total rows: {{len(rows)}}")
print(f"Sum: {{total}}")

WRONG OUTPUT (DO NOT DO THIS):
"The analysis shows that..." <- THIS IS WRONG, NO NATURAL LANGUAGE

{file_context}USER REQUEST: {prompt}

OUTPUT ONLY {language.upper()} CODE:"""

        result = await self.run(full_prompt, show_in_terminal=show_in_terminal)

        if result.success:
            # Clean up generated code
            generated_code = self._extract_code(result.output, language)
            result.generated_code = generated_code

        return result

    def _extract_code(self, output: str, language: str) -> str:
        """Extract code from OpenCode output, removing markdown if present."""
        code = output.strip()

        # Remove markdown code blocks if present
        if code.startswith("```"):
            lines = code.split("\n")
            # Find start and end of code block
            start_idx = 0
            end_idx = len(lines)

            for i, line in enumerate(lines):
                if line.startswith("```") and i == 0:
                    start_idx = 1
                elif line.strip() == "```" and i > 0:
                    end_idx = i
                    break

            code = "\n".join(lines[start_idx:end_idx])

        code = code.strip()

        # Validate that output looks like code, not an explanation
        if language == "python":
            code = self._validate_python_code(code)

        return code

    def _validate_python_code(self, code: str) -> str:
        """
        Validate that output looks like Python code.
        If it's an explanation, try to extract code or wrap in print().
        """
        if not code:
            return code

        first_line = code.split('\n')[0].strip().lower()

        # Valid Python code typically starts with:
        valid_starts = [
            'import ', 'from ', 'def ', 'class ', 'if ', 'for ', 'while ',
            'try:', 'with ', 'async ', '@', '#', '"""', "'''",
            # Variable assignments
        ]

        # Check if first line starts with valid Python syntax
        is_valid_code = any(first_line.startswith(s) for s in valid_starts)

        # Also check for variable assignment pattern (name = ...)
        if not is_valid_code:
            import re
            if re.match(r'^[a-z_][a-z0-9_]*\s*=', first_line):
                is_valid_code = True

        # If it looks like an explanation (starts with "The", "This", "I ", etc.)
        explanation_starts = ['the ', 'this ', 'i ', 'here ', 'based ', 'analysis', 'result']
        is_explanation = any(first_line.startswith(s) for s in explanation_starts)

        if is_explanation and not is_valid_code:
            # The model returned an explanation instead of code
            # Try to find code blocks within the response
            code_block_match = re.search(r'```(?:python)?\s*([\s\S]*?)\s*```', code)
            if code_block_match:
                return code_block_match.group(1).strip()

            # No code found - wrap the explanation in a print so user sees the response
            logger.warning("Model returned explanation instead of code, wrapping in print()")
            escaped = code.replace('\\', '\\\\').replace('"', '\\"').replace('\n', '\\n')
            return f'''# Note: The AI returned an explanation instead of executable code
# Original response wrapped below:
print("""{code}""")'''

        return code

    def parse_json_output(self, output: str) -> Optional[Dict[str, Any]]:
        """Extract JSON from OpenCode output."""
        try:
            return json.loads(output)
        except json.JSONDecodeError:
            pass

        # Try to find JSON in markdown code block
        json_match = re.search(r'```(?:json)?\s*([\s\S]*?)\s*```', output)
        if json_match:
            try:
                return json.loads(json_match.group(1))
            except json.JSONDecodeError:
                pass

        # Try to find raw JSON object or array
        json_match = re.search(r'(\{[\s\S]*\}|\[[\s\S]*\])', output)
        if json_match:
            try:
                return json.loads(json_match.group(1))
            except json.JSONDecodeError:
                pass

        return None


# =============================================================================
# CONVENIENCE FUNCTIONS
# =============================================================================

_adapter_cache: Dict[str, OpenCodeAdapter] = {}


def get_opencode_adapter(model_key: str = None) -> OpenCodeAdapter:
    """Get or create OpenCode adapter instance."""
    global _adapter_cache

    model_key = model_key or DEFAULT_MODEL_KEY

    if model_key not in _adapter_cache:
        _adapter_cache[model_key] = OpenCodeAdapter(model_key=model_key)

    return _adapter_cache[model_key]


async def generate_code_with_opencode(
    prompt: str,
    language: str = "python",
    model_key: str = None,
    show_in_terminal: bool = False,
    file_content: Optional[str] = None,
    file_name: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Convenience function to generate code with OpenCode.

    Args:
        prompt: Natural language description
        language: Target language
        model_key: Model to use (minimax-m2.1, kimi-k2, glm-4.7)
        show_in_terminal: If True, display generation progress in terminal
        file_content: Optional file content to analyze
        file_name: Optional file name for context

    Returns:
        Dict with generated code and metadata
    """
    adapter = get_opencode_adapter(model_key)
    result = await adapter.generate_code(
        prompt,
        language,
        show_in_terminal=show_in_terminal,
        file_content=file_content,
        file_name=file_name,
    )

    return {
        "success": result.success,
        "generated_code": result.generated_code or result.output,
        "error": result.error,
        "model_used": result.model_used,
        "tokens_used": result.tokens_used,
        "duration_ms": result.duration_ms,
    }


def list_available_models() -> Dict[str, Any]:
    """List available models for code generation."""
    return {
        "default": DEFAULT_MODEL_KEY,
        "models": {
            key: {
                "id": info["id"],
                "name": info["name"],
            }
            for key, info in NEBIUS_MODELS.items()
        },
    }
