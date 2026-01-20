"""
OpenCode Adapter for Analysis Worker

Python wrapper for the OpenCode CLI that enables:
- Running analysis prompts via subprocess
- Streaming JSON output parsing
- Model selection (default: Nebius/Kimi K2 via Token Factory)
- Session management for multi-turn conversations
- Dynamic config generation for Nebius provider
- Configurable execution modes (subprocess/docker) for cloud vs desktop

Execution Modes:
- subprocess: Default for cloud/backend. Direct subprocess execution.
- docker: Optional containerized execution for stronger isolation.
- (Future: pty mode for Electron desktop app with terminal emulation)

Usage:
    # Cloud backend (default)
    adapter = OpenCodeAdapter(model="nebius-token-factory/moonshotai/Kimi-K2-Instruct")
    result = await adapter.run("Analyze this signal: ...")
    
    # With Docker isolation
    adapter = OpenCodeAdapter(execution_mode="docker")
    result = await adapter.run("Analyze this signal: ...")
"""
import asyncio
import json
import logging
import os
import resource
import shutil
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, AsyncIterator, Dict, List, Literal, Optional
from uuid import UUID

from app.core.config import settings
from app.services.opencode_config import (
    ensure_opencode_config,
    get_nebius_model_id,
    DEFAULT_NEBIUS_MODEL,
    get_config_dir,
)

logger = logging.getLogger(__name__)


# =============================================================================
# EXECUTION MODES
# =============================================================================

class ExecutionMode(str, Enum):
    """Execution mode for OpenCode CLI."""
    SUBPROCESS = "subprocess"  # Direct subprocess (default for cloud)
    DOCKER = "docker"          # Docker container isolation
    # PTY = "pty"              # Future: PTY for Electron desktop


@dataclass
class ExecutionConfig:
    """Configuration for execution environment."""
    mode: ExecutionMode = ExecutionMode.SUBPROCESS
    
    # Resource limits (subprocess mode)
    max_memory_mb: int = 512        # Max memory in MB
    max_cpu_time_seconds: int = 300  # Max CPU time
    
    # Docker config (docker mode)
    docker_image: str = "node:22-slim"
    docker_network: str = "none"    # Network isolation
    docker_mount_config: bool = True  # Mount config dir
    
    # Common
    working_dir: Optional[str] = None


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
    events: List[OpenCodeEvent]
    error: Optional[str] = None
    model_used: Optional[str] = None
    tokens_used: Optional[int] = None
    duration_ms: Optional[int] = None
    session_id: Optional[str] = None


class OpenCodeAdapter:
    """
    Adapter for OpenCode CLI.
    
    Spawns opencode as a subprocess and parses JSON output.
    Supports both synchronous (wait for completion) and streaming modes.
    
    Supports Nebius Token Factory for Kimi K2 model via dynamic config generation.
    Available providers: nebius-token-factory, anthropic, openai, google, groq, opencode
    
    Execution Modes:
    - subprocess: Direct execution with optional resource limits (default)
    - docker: Containerized execution for stronger isolation
    """
    
    def __init__(
        self,
        model: str = None,  # Default to Nebius Kimi K2
        timeout: float = 120.0,
        working_dir: Optional[str] = None,
        use_nebius: bool = True,
        execution_mode: Literal["subprocess", "docker"] = "subprocess",
        execution_config: Optional[ExecutionConfig] = None,
    ):
        """
        Initialize OpenCode adapter.
        
        Args:
            model: Model to use in provider/model format. If None, uses Nebius Kimi K2.
            timeout: Timeout in seconds for command execution
            working_dir: Working directory for opencode (defaults to temp dir)
            use_nebius: If True and model is None, use Nebius Kimi K2 as default
            execution_mode: "subprocess" (default) or "docker" for containerized execution
            execution_config: Optional ExecutionConfig for advanced settings
        """
        # Set default model
        if model is None:
            if use_nebius and settings.NEBIUS_API_KEY:
                self.model = get_nebius_model_id(DEFAULT_NEBIUS_MODEL)
            else:
                self.model = "anthropic/claude-sonnet-4-5"
        else:
            # If model looks like a Nebius model, ensure proper format
            if "kimi" in model.lower() or "nebius" in model.lower():
                self.model = get_nebius_model_id(model)
            else:
                self.model = model
        
        self.timeout = timeout
        self.working_dir = working_dir
        
        # Execution configuration
        self.execution_mode = ExecutionMode(execution_mode)
        self.execution_config = execution_config or ExecutionConfig(mode=self.execution_mode)
        
        # Find opencode path (for subprocess mode)
        if self.execution_mode == ExecutionMode.SUBPROCESS:
            self._opencode_path = self._find_opencode()
        else:
            self._opencode_path = "opencode"  # Will be resolved in container
        
        logger.info(f"OpenCodeAdapter initialized: model={self.model}, mode={self.execution_mode.value}")
        
    def _find_opencode(self) -> str:
        """Find opencode executable path."""
        # Check if opencode is in PATH
        opencode_path = shutil.which("opencode")
        if opencode_path:
            return opencode_path
        
        # Check common locations
        common_paths = [
            os.path.expanduser("~/.nvm/versions/node/v22.14.0/bin/opencode"),
            "/usr/local/bin/opencode",
            "/opt/homebrew/bin/opencode",
        ]
        for path in common_paths:
            if os.path.exists(path):
                return path
        
        raise RuntimeError("OpenCode CLI not found. Install with: npm install -g opencode")
    
    async def run(
        self,
        message: str,
        session_id: Optional[str] = None,
        files: Optional[List[str]] = None,
        agent: Optional[str] = None,
    ) -> OpenCodeResult:
        """
        Run OpenCode with a message and return the result.
        
        Args:
            message: The prompt/message to send
            session_id: Optional session ID to continue
            files: Optional list of file paths to attach
            agent: Optional agent name to use
            
        Returns:
            OpenCodeResult with output and metadata
        """
        if self.execution_mode == ExecutionMode.DOCKER:
            return await self._run_docker(message, session_id, files, agent)
        else:
            return await self._run_subprocess(message, session_id, files, agent)
    
    async def _run_subprocess(
        self,
        message: str,
        session_id: Optional[str] = None,
        files: Optional[List[str]] = None,
        agent: Optional[str] = None,
    ) -> OpenCodeResult:
        """Run OpenCode via direct subprocess (default mode)."""
        start_time = datetime.utcnow()
        events: List[OpenCodeEvent] = []
        output_lines: List[str] = []
        
        # Build command
        cmd = [
            self._opencode_path,
            "run",
            message,
            "--model", self.model,
            "--format", "json",
        ]
        
        if session_id:
            cmd.extend(["--session", session_id])
        
        if files:
            for f in files:
                cmd.extend(["--file", f])
        
        if agent:
            cmd.extend(["--agent", agent])
        
        logger.info(f"Running OpenCode (subprocess): {' '.join(cmd[:5])}...")
        
        try:
            # Build environment with API keys and dynamic config
            # This generates opencode.json with Nebius provider configured
            subprocess_env = ensure_opencode_config()
            
            logger.debug(f"OpenCode env configured with OPENCODE_CONFIG={subprocess_env.get('OPENCODE_CONFIG')}")
            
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
                        timestamp=datetime.utcnow(),
                    )
                    events.append(event)
                    
                    # Extract useful info from events
                    # OpenCode uses different event formats in different versions
                    if event.type == "session.start":
                        session_id_found = event_data.get("properties", {}).get("sessionID")
                    elif event.type == "step_start":
                        # New format: step_start contains sessionID
                        session_id_found = event_data.get("sessionID")
                    elif event.type == "text":
                        # New format: text event with part.text
                        text = event_data.get("part", {}).get("text", "")
                        if text:
                            output_lines.append(text)
                    elif event.type == "message.part.text":
                        # Legacy format
                        text = event_data.get("part", {}).get("text", "")
                        if text:
                            output_lines.append(text)
                    elif event.type == "message.complete":
                        # Final message with full content
                        content = event_data.get("message", {}).get("content", [])
                        for part in content:
                            if part.get("type") == "text":
                                output_lines.append(part.get("text", ""))
                    elif event.type == "step_finish":
                        # New format: step_finish contains tokens
                        tokens = event_data.get("part", {}).get("tokens", {})
                        if tokens:
                            tokens_used = tokens.get("input", 0) + tokens.get("output", 0)
                    elif event.type == "session.summary":
                        # Legacy format
                        usage = event_data.get("usage", {})
                        tokens_used = usage.get("input", 0) + usage.get("output", 0)
                        model_used = event_data.get("model")
                        
                except json.JSONDecodeError:
                    # Not JSON, might be plain text output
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
            duration_ms = int((datetime.utcnow() - start_time).total_seconds() * 1000)
            
            return OpenCodeResult(
                success=True,
                output="\n".join(output_lines),
                events=events,
                model_used=model_used or self.model,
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
    
    async def _run_docker(
        self,
        message: str,
        session_id: Optional[str] = None,
        files: Optional[List[str]] = None,
        agent: Optional[str] = None,
    ) -> OpenCodeResult:
        """
        Run OpenCode in a Docker container for isolation.
        
        This mode provides:
        - Process isolation from host system
        - Network isolation (optional)
        - Resource limits via Docker
        - Useful for cloud deployments requiring stronger isolation
        """
        start_time = datetime.utcnow()
        events: List[OpenCodeEvent] = []
        output_lines: List[str] = []
        
        # Ensure config is generated
        subprocess_env = ensure_opencode_config()
        config_dir = str(get_config_dir())
        
        # Build Docker command
        docker_cmd = [
            "docker", "run",
            "--rm",                         # Remove container after exit
            "-i",                           # Interactive (for stdin)
            f"--network={self.execution_config.docker_network}",  # Network isolation
            f"--memory={self.execution_config.max_memory_mb}m",   # Memory limit
            f"--cpus=1",                    # CPU limit
        ]
        
        # Mount config directory if enabled
        if self.execution_config.docker_mount_config:
            docker_cmd.extend(["-v", f"{config_dir}:/root/.config/opencode:ro"])
        
        # Pass environment variables
        if settings.NEBIUS_API_KEY:
            docker_cmd.extend(["-e", f"NEBIUS_API_KEY={settings.NEBIUS_API_KEY}"])
        docker_cmd.extend(["-e", "NO_COLOR=1"])
        docker_cmd.extend(["-e", "OPENCODE_CONFIG=/root/.config/opencode/opencode.json"])
        
        # Add image and command
        docker_cmd.extend([
            self.execution_config.docker_image,
            "npx", "opencode", "run", message,
            "--model", self.model,
            "--format", "json",
        ])
        
        if session_id:
            docker_cmd.extend(["--session", session_id])
        
        if agent:
            docker_cmd.extend(["--agent", agent])
        
        logger.info(f"Running OpenCode (docker): {self.execution_config.docker_image}")
        
        try:
            # Create subprocess for Docker
            process = await asyncio.create_subprocess_exec(
                *docker_cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            
            # Read output with timeout
            try:
                stdout, stderr = await asyncio.wait_for(
                    process.communicate(),
                    timeout=self.timeout
                )
            except asyncio.TimeoutError:
                # Kill docker container
                process.kill()
                await process.wait()
                return OpenCodeResult(
                    success=False,
                    output="",
                    events=events,
                    error=f"Docker execution timed out after {self.timeout}s",
                )
            
            # Parse output (same as subprocess mode)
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
                        timestamp=datetime.utcnow(),
                    )
                    events.append(event)
                    
                    # Extract useful info (same parsing logic)
                    if event.type in ("session.start", "step_start"):
                        session_id_found = event_data.get("sessionID") or event_data.get("properties", {}).get("sessionID")
                    elif event.type == "text":
                        text = event_data.get("part", {}).get("text", "")
                        if text:
                            output_lines.append(text)
                    elif event.type == "step_finish":
                        tokens = event_data.get("part", {}).get("tokens", {})
                        if tokens:
                            tokens_used = tokens.get("input", 0) + tokens.get("output", 0)
                            
                except json.JSONDecodeError:
                    output_lines.append(line)
            
            # Check for errors
            if process.returncode != 0:
                stderr_text = stderr.decode("utf-8", errors="replace")
                return OpenCodeResult(
                    success=False,
                    output="\n".join(output_lines),
                    events=events,
                    error=stderr_text or f"Docker execution failed with code {process.returncode}",
                    session_id=session_id_found,
                )
            
            # Calculate duration
            duration_ms = int((datetime.utcnow() - start_time).total_seconds() * 1000)
            
            return OpenCodeResult(
                success=True,
                output="\n".join(output_lines),
                events=events,
                model_used=model_used or self.model,
                tokens_used=tokens_used,
                duration_ms=duration_ms,
                session_id=session_id_found,
            )
            
        except Exception as e:
            logger.exception(f"Docker OpenCode execution failed: {e}")
            return OpenCodeResult(
                success=False,
                output="",
                events=events,
                error=str(e),
            )
    
    async def run_stream(
        self,
        message: str,
        session_id: Optional[str] = None,
    ) -> AsyncIterator[OpenCodeEvent]:
        """
        Run OpenCode and stream events as they arrive.
        
        Yields OpenCodeEvent objects as they're received.
        """
        cmd = [
            self._opencode_path,
            "run",
            message,
            "--model", self.model,
            "--format", "json",
        ]
        
        if session_id:
            cmd.extend(["--session", session_id])
        
        # Build environment with API keys and dynamic config
        subprocess_env = ensure_opencode_config()
        
        process = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=self.working_dir,
            env=subprocess_env,
        )
        
        try:
            async for line in process.stdout:
                line_text = line.decode("utf-8", errors="replace").strip()
                if not line_text:
                    continue
                
                try:
                    event_data = json.loads(line_text)
                    yield OpenCodeEvent(
                        type=event_data.get("type", "unknown"),
                        data=event_data,
                        timestamp=datetime.utcnow(),
                    )
                except json.JSONDecodeError:
                    # Plain text, wrap in event
                    yield OpenCodeEvent(
                        type="text",
                        data={"text": line_text},
                        timestamp=datetime.utcnow(),
                    )
        finally:
            if process.returncode is None:
                process.kill()
                await process.wait()
    
    def parse_json_output(self, output: str) -> Optional[Dict[str, Any]]:
        """
        Extract JSON from OpenCode output.
        
        Handles cases where JSON is embedded in markdown code blocks.
        """
        # Try direct JSON parse
        try:
            return json.loads(output)
        except json.JSONDecodeError:
            pass
        
        # Try to find JSON in markdown code block
        import re
        
        # Match ```json ... ``` or ``` ... ```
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


# Singleton instance for reuse
_adapter_instance: Optional[OpenCodeAdapter] = None


def get_opencode_adapter(
    model: str = None,
    use_nebius: bool = True,
    execution_mode: Literal["subprocess", "docker"] = None,
) -> OpenCodeAdapter:
    """
    Get or create OpenCode adapter instance.
    
    Args:
        model: Model to use. If None, uses Nebius Kimi K2 (if available) or Claude.
        use_nebius: Whether to prefer Nebius as default provider.
        execution_mode: "subprocess" or "docker". If None, uses OPENCODE_EXECUTION_MODE from settings.
    """
    global _adapter_instance
    
    # Determine effective model
    if model is None and use_nebius and settings.NEBIUS_API_KEY:
        effective_model = get_nebius_model_id(DEFAULT_NEBIUS_MODEL)
    elif model is None:
        effective_model = "anthropic/claude-sonnet-4-5"
    else:
        effective_model = model
    
    # Determine execution mode from settings if not specified
    effective_mode = execution_mode or settings.OPENCODE_EXECUTION_MODE
    
    # Build execution config for docker mode
    exec_config = None
    if effective_mode == "docker":
        exec_config = ExecutionConfig(
            mode=ExecutionMode.DOCKER,
            docker_image=settings.OPENCODE_DOCKER_IMAGE,
        )
    
    # Check if we need a new instance (model or execution mode changed)
    needs_new = (
        _adapter_instance is None or 
        _adapter_instance.model != effective_model or
        _adapter_instance.execution_mode.value != effective_mode
    )
    
    if needs_new:
        _adapter_instance = OpenCodeAdapter(
            model=effective_model, 
            use_nebius=use_nebius,
            execution_mode=effective_mode,
            execution_config=exec_config,
        )
    return _adapter_instance


async def analyze_with_opencode(
    prompt: str,
    context: Optional[Dict[str, Any]] = None,
    model: str = None,
    use_nebius: bool = True,
) -> Dict[str, Any]:
    """
    Convenience function to run analysis with OpenCode.
    
    Args:
        prompt: The analysis prompt
        context: Optional context dict to include in prompt
        model: Model to use. If None, uses Nebius Kimi K2 (if available) or Claude.
        use_nebius: Whether to prefer Nebius as default provider.
        
    Returns:
        Dict with analysis result or error
    """
    adapter = get_opencode_adapter(model, use_nebius=use_nebius)
    
    # Build full prompt with context
    full_prompt = prompt
    if context:
        full_prompt = f"""Context:
```json
{json.dumps(context, indent=2)}
```

{prompt}

Return your analysis as valid JSON."""
    
    result = await adapter.run(full_prompt)
    
    if not result.success:
        return {
            "success": False,
            "error": result.error,
        }
    
    # Try to parse JSON from output
    parsed = adapter.parse_json_output(result.output)
    
    return {
        "success": True,
        "result": parsed or result.output,
        "raw_output": result.output,
        "model_used": result.model_used,
        "tokens_used": result.tokens_used,
        "duration_ms": result.duration_ms,
        "session_id": result.session_id,
    }
