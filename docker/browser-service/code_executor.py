"""
Code Executor Module for Unified Agent Container

Executes code in the terminal (xterm/tmux) and captures output.
Supports Python, JavaScript/Node.js, and shell commands.

Features:
- Execute code and display in visible terminal
- Capture stdout/stderr for API response
- Support multiple languages (python, javascript, shell)
- Execute in tmux session for persistence
"""
import asyncio
import json
import logging
import os
import subprocess
import tempfile
import time
import uuid
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)


class CodeLanguage(str, Enum):
    """Supported code languages."""
    PYTHON = "python"
    JAVASCRIPT = "javascript"
    SHELL = "shell"


@dataclass
class CodeExecutionResult:
    """Result from code execution."""
    success: bool
    output: str
    error: Optional[str] = None
    exit_code: int = 0
    language: str = "python"
    duration_ms: Optional[int] = None
    execution_id: Optional[str] = None


# Directory for code execution workspace
WORKSPACE_DIR = Path("/tmp/code-workspace")
WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)


def get_file_extension(language: CodeLanguage) -> str:
    """Get file extension for language."""
    extensions = {
        CodeLanguage.PYTHON: ".py",
        CodeLanguage.JAVASCRIPT: ".js",
        CodeLanguage.SHELL: ".sh",
    }
    return extensions.get(language, ".txt")


def get_executor_command(language: CodeLanguage, filepath: str) -> list[str]:
    """Get the command to execute code for a given language."""
    commands = {
        CodeLanguage.PYTHON: ["python3", filepath],
        CodeLanguage.JAVASCRIPT: ["node", filepath],
        CodeLanguage.SHELL: ["bash", filepath],
    }
    return commands.get(language, ["cat", filepath])


async def execute_code(
    code: str,
    language: str = "python",
    show_in_terminal: bool = True,
    timeout: float = 60.0,
    execution_id: Optional[str] = None,
) -> CodeExecutionResult:
    """
    Execute code and capture output.

    Args:
        code: The code to execute
        language: Language (python, javascript, shell)
        show_in_terminal: If True, also display in xterm/tmux
        timeout: Timeout in seconds
        execution_id: Optional ID for tracking

    Returns:
        CodeExecutionResult with output and status
    """
    start_time = time.time()
    execution_id = execution_id or str(uuid.uuid4())[:8]

    try:
        lang = CodeLanguage(language.lower())
    except ValueError:
        lang = CodeLanguage.PYTHON

    # Create temp file for code
    ext = get_file_extension(lang)
    code_file = WORKSPACE_DIR / f"exec_{execution_id}{ext}"

    try:
        # Write code to file
        code_file.write_text(code)
        logger.info(f"Executing {lang.value} code: {code_file}")

        # Get executor command
        cmd = get_executor_command(lang, str(code_file))

        # If showing in terminal, send command to tmux
        if show_in_terminal:
            await _send_to_tmux(code, lang, str(code_file))

        # Execute and capture output
        try:
            process = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=str(WORKSPACE_DIR),
            )

            stdout, stderr = await asyncio.wait_for(
                process.communicate(),
                timeout=timeout
            )

            stdout_text = stdout.decode("utf-8", errors="replace")
            stderr_text = stderr.decode("utf-8", errors="replace")

            duration_ms = int((time.time() - start_time) * 1000)

            if process.returncode != 0:
                return CodeExecutionResult(
                    success=False,
                    output=stdout_text,
                    error=stderr_text or f"Exit code: {process.returncode}",
                    exit_code=process.returncode,
                    language=lang.value,
                    duration_ms=duration_ms,
                    execution_id=execution_id,
                )

            return CodeExecutionResult(
                success=True,
                output=stdout_text,
                error=stderr_text if stderr_text else None,
                exit_code=0,
                language=lang.value,
                duration_ms=duration_ms,
                execution_id=execution_id,
            )

        except asyncio.TimeoutError:
            return CodeExecutionResult(
                success=False,
                output="",
                error=f"Execution timed out after {timeout}s",
                exit_code=-1,
                language=lang.value,
                duration_ms=int((time.time() - start_time) * 1000),
                execution_id=execution_id,
            )

    except Exception as e:
        logger.exception(f"Code execution failed: {e}")
        return CodeExecutionResult(
            success=False,
            output="",
            error=str(e),
            exit_code=-1,
            language=lang.value,
            duration_ms=int((time.time() - start_time) * 1000),
            execution_id=execution_id,
        )
    finally:
        # Clean up temp file after a delay (keep for debugging)
        asyncio.create_task(_cleanup_file_delayed(code_file, delay=60))


async def _send_to_tmux(code: str, language: CodeLanguage, filepath: str):
    """Send code execution to tmux session for visible output."""
    try:
        # Check if tmux session exists
        check_result = subprocess.run(
            ["tmux", "has-session", "-t", "code"],
            capture_output=True,
        )

        if check_result.returncode != 0:
            logger.warning("tmux session 'code' not found, attempting to create it...")
            # Try to create the session
            create_result = subprocess.run(
                ["tmux", "new-session", "-d", "-s", "code", "-x", "120", "-y", "30"],
                capture_output=True,
            )
            if create_result.returncode != 0:
                logger.error(f"Failed to create tmux session: {create_result.stderr.decode()}")
                return
            logger.info("Created tmux session 'code'")

        # Clear previous output and show execution info
        await _run_tmux_command(["tmux", "send-keys", "-t", "code", "", "C-c"])  # Cancel any running
        await asyncio.sleep(0.1)
        await _run_tmux_command(["tmux", "send-keys", "-t", "code", "clear", "Enter"])
        await asyncio.sleep(0.1)

        # Show execution header
        header = f"# Executing {language.value} code..."
        await _run_tmux_command(["tmux", "send-keys", "-t", "code", f"echo '{header}'", "Enter"])
        await asyncio.sleep(0.1)

        # Execute the code
        if language == CodeLanguage.PYTHON:
            cmd = f"python3 {filepath}"
        elif language == CodeLanguage.JAVASCRIPT:
            cmd = f"node {filepath}"
        else:
            cmd = f"bash {filepath}"

        await _run_tmux_command(["tmux", "send-keys", "-t", "code", cmd, "Enter"])

    except Exception as e:
        logger.warning(f"Failed to send to tmux: {e}")


async def _run_tmux_command(cmd: list[str]):
    """Run a tmux command asynchronously."""
    process = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    await process.communicate()


async def _cleanup_file_delayed(filepath: Path, delay: float = 60):
    """Clean up file after a delay."""
    await asyncio.sleep(delay)
    try:
        if filepath.exists():
            filepath.unlink()
    except Exception:
        pass


async def generate_and_execute_code(
    prompt: str,
    language: str = "python",
    llm_client: Any = None,
    show_in_terminal: bool = True,
    timeout: float = 60.0,
) -> dict[str, Any]:
    """
    Use LLM to generate code from prompt, then execute it.

    Args:
        prompt: Natural language description of what code should do
        language: Target language (python, javascript, shell)
        llm_client: LLM client for code generation
        show_in_terminal: Display execution in terminal
        timeout: Execution timeout

    Returns:
        Dict with generated code and execution result
    """
    if llm_client is None:
        return {
            "success": False,
            "error": "LLM client not provided",
            "generated_code": None,
            "execution_result": None,
        }

    # Generate code using LLM
    system_prompt = f"""You are a code generation assistant. Generate {language} code based on the user's request.

Rules:
1. Output ONLY the code, no explanations or markdown
2. Code should be complete and executable
3. Include any necessary imports
4. For data analysis, use pandas and numpy
5. Print results to stdout
6. Handle errors gracefully
"""

    try:
        # Use tuple format for messages (compatible with langchain-openai)
        messages = [
            ("system", system_prompt),
            ("human", prompt),
        ]

        # Call LLM using langchain's async invoke
        response = await llm_client.ainvoke(messages)
        generated_code = response.content.strip()

        # Clean up code (remove markdown if present)
        if generated_code.startswith("```"):
            lines = generated_code.split("\n")
            # Remove first line (```language) and last line (```)
            if lines[-1].strip() == "```":
                lines = lines[1:-1]
            else:
                lines = lines[1:]
            generated_code = "\n".join(lines)

        # Execute the generated code
        result = await execute_code(
            code=generated_code,
            language=language,
            show_in_terminal=show_in_terminal,
            timeout=timeout,
        )

        return {
            "success": result.success,
            "generated_code": generated_code,
            "execution_result": {
                "success": result.success,
                "output": result.output,
                "error": result.error,
                "exit_code": result.exit_code,
                "language": result.language,
                "duration_ms": result.duration_ms,
                "execution_id": result.execution_id,
            },
        }

    except Exception as e:
        logger.exception(f"Code generation/execution failed: {e}")
        return {
            "success": False,
            "error": str(e),
            "generated_code": None,
            "execution_result": None,
        }


# Quick test function
async def test_execution():
    """Test code execution."""
    # Test Python
    result = await execute_code(
        code='print("Hello from Python!")\nprint(2 + 2)',
        language="python",
        show_in_terminal=False,
    )
    print(f"Python test: {result}")

    # Test JavaScript
    result = await execute_code(
        code='console.log("Hello from JavaScript!");',
        language="javascript",
        show_in_terminal=False,
    )
    print(f"JavaScript test: {result}")


if __name__ == "__main__":
    asyncio.run(test_execution())
