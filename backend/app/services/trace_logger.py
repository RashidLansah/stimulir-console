"""
Trace Logger Service - Comprehensive logging for agent executions.

Provides:
- Easy-to-use context manager for chat sessions
- Automatic timing and token tracking
- Tool call logging with duration
- Debug event logging

Usage:
    async with ChatTraceLogger(db, task_id=task.id) as trace:
        trace.set_model("gpt-4o", "openai")

        # Log messages
        await trace.log_user_message("Find invoice for Acme Corp")
        await trace.log_assistant_message("I'll search for that invoice...")

        # Log tool calls
        tool_call = await trace.log_tool_call("search_gmail", {"query": "Acme Corp invoice"})
        result = perform_search()
        await trace.complete_tool_call(tool_call, output=result)

        # Log events
        await trace.log_info("Found 3 potential matches")
        await trace.log_error("Failed to parse email", {"email_id": "123"})
"""
import uuid
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any, Dict, List, Optional
import re

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import func, select

from app.models.agent_trace import (
    AgentChat,
    AgentMessage,
    AgentToolCall,
    AgentDebugLog,
    MessageRole,
    ToolCallStatus,
    DebugSeverity,
)
from app.models.business_operation import BusinessOperation


FINANCE_CONTEXT_DEFAULTS = {
    "agent_ping": {
        "domain": "finance_accounting",
        "operation_type": "reporting",
        "thread_type": "month_workspace",
        "mode_context": "list",
    },
    "agent_chat_browser": {
        "domain": "finance_accounting",
        "operation_type": "month_end_close",
        "thread_type": "task_thread",
        "mode_context": "swipe",
    },
}

def _estimate_tokens_from_chars(char_count: int) -> int:
    # Heuristic: ~4 chars/token for English-ish text.
    return max(1, (char_count + 3) // 4)


class ChatTraceLogger:
    """
    Logger for agent chat sessions.

    Tracks messages, tool calls, and debug events for a single agent execution.
    """

    def __init__(
        self,
        db: AsyncSession,
        *,
        task_id: uuid.UUID = None,
        business_profile_id: uuid.UUID = None,
        context_type: str = None,
        prompt_key: str = None,
        prompt_version: int = None,
        business_operation_domain: str = None,
        business_operation_type: str = None,
        business_operation_thread_type: str = None,
        business_operation_month_key: str = None,
        business_operation_mode_context: str = None,
        created_by: uuid.UUID = None,
        existing_chat: AgentChat | None = None,
        close_chat_on_complete: bool = True,
    ):
        self.db = db
        self.task_id = task_id
        self.business_profile_id = business_profile_id
        self.context_type = context_type
        self.prompt_key = prompt_key
        self.prompt_version = prompt_version
        self.business_operation_domain = business_operation_domain
        self.business_operation_type = business_operation_type
        self.business_operation_thread_type = business_operation_thread_type
        self.business_operation_month_key = business_operation_month_key
        self.business_operation_mode_context = business_operation_mode_context
        self.created_by = created_by
        self.close_chat_on_complete = close_chat_on_complete

        self.chat: Optional[AgentChat] = existing_chat
        self._sequence_number = 0
        self._started = False

    async def __aenter__(self) -> "ChatTraceLogger":
        """Start the chat session."""
        await self.start()
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """Complete the chat session."""
        if exc_type:
            await self.complete(success=False, error=str(exc_val))
        else:
            await self.complete(success=True)

    async def start(self) -> "ChatTraceLogger":
        """Initialize the chat session."""
        if self._started:
            return self

        if self.chat is not None:
            result = await self.db.execute(
                select(func.max(AgentMessage.sequence_number)).where(AgentMessage.chat_id == self.chat.id)
            )
            self._sequence_number = result.scalar_one_or_none() or 0
            self._started = True
            return self

        self.chat = AgentChat(
            id=uuid.uuid4(),
            task_id=self.task_id,
            business_profile_id=self.business_profile_id,
            context_type=self.context_type,
            prompt_key=self.prompt_key,
            prompt_version=self.prompt_version,
            status="running",
            started_at=datetime.utcnow(),
        )

        operation = await self._resolve_or_create_business_operation()
        if operation is not None:
            self.chat.business_operation_id = operation.id

        self.db.add(self.chat)
        await self.db.flush()

        # Log session start
        await self._log_event(
            AgentDebugLog.EVENT_RECORDING_START,
            "Agent execution started",
            {
                "task_id": str(self.task_id) if self.task_id else None,
                "context_type": self.context_type,
                "prompt_key": self.prompt_key,
            }
        )

        self._started = True
        return self

    def _normalized_month_key(self) -> Optional[str]:
        if self.business_operation_month_key and re.match(r"^\d{4}-(0[1-9]|1[0-2])$", self.business_operation_month_key):
            return self.business_operation_month_key
        fallback_type = self.business_operation_type or FINANCE_CONTEXT_DEFAULTS.get(self.context_type or "", {}).get("operation_type")
        return datetime.utcnow().strftime("%Y-%m") if fallback_type else None

    async def _resolve_or_create_business_operation(self) -> Optional[BusinessOperation]:
        """Resolve existing business operation or create one for finance-scoped traces."""
        if not self.business_profile_id:
            return None

        defaults = FINANCE_CONTEXT_DEFAULTS.get(self.context_type or "", {})
        operation_type = self.business_operation_type or defaults.get("operation_type")
        if not operation_type:
            return None

        month_key = self._normalized_month_key()
        if not month_key:
            return None

        domain = self.business_operation_domain or defaults.get("domain") or "finance_accounting"
        thread_type = self.business_operation_thread_type or defaults.get("thread_type") or "task_thread"
        mode_context = self.business_operation_mode_context or defaults.get("mode_context") or "swipe"

        stmt = select(BusinessOperation).where(
            BusinessOperation.business_profile_id == self.business_profile_id,
            BusinessOperation.domain == domain,
            BusinessOperation.operation_type == operation_type,
            BusinessOperation.thread_type == thread_type,
            BusinessOperation.month_key == month_key,
            BusinessOperation.task_id == self.task_id,
        )
        result = await self.db.execute(stmt)
        existing = result.scalar_one_or_none()
        if existing:
            return existing

        operation = BusinessOperation(
            id=uuid.uuid4(),
            business_profile_id=self.business_profile_id,
            task_id=self.task_id,
            domain=domain,
            operation_type=operation_type,
            thread_type=thread_type,
            month_key=month_key,
            mode_context=mode_context,
            created_by=self.created_by,
        )
        self.db.add(operation)
        await self.db.flush()
        return operation

    async def complete(self, success: bool = True, error: str = None):
        """Mark the chat session as completed."""
        if not self.chat:
            return

        if not self.close_chat_on_complete:
            await self.db.commit()
            return

        # If provider/model doesn't report usage (common in browser-use / Kimi), estimate tokens
        # from logged messages so UI can show budgeting per chat/task.
        if self.chat.total_tokens is None:
            try:
                res = await self.db.execute(
                    select(AgentMessage.content, AgentMessage.json_response).where(AgentMessage.chat_id == self.chat.id)
                )
                chars = 0
                for content, json_resp in res.all():
                    if content:
                        chars += len(content)
                    if json_resp is not None:
                        try:
                            import json as _json
                            chars += len(_json.dumps(json_resp))
                        except Exception:
                            pass
                est_total = _estimate_tokens_from_chars(chars) if chars > 0 else None
                if est_total is not None:
                    # Store only total by default; avoid pretending in/out split.
                    self.chat.total_tokens = est_total
            except Exception:
                pass

        self.chat.complete(success=success, error=error)

        await self._log_event(
            AgentDebugLog.EVENT_RECORDING_END,
            f"Agent execution {'completed' if success else 'failed'}",
            {
                "success": success,
                "error": error,
                "duration_ms": self.chat.duration_ms,
                "total_messages": self._sequence_number,
            },
            severity=DebugSeverity.INFO if success else DebugSeverity.ERROR
        )

        await self.db.commit()

    async def checkpoint(self):
        """
        Commit current trace state to database.

        Call this before long-running operations (like browser execution)
        to ensure traces are persisted even if the operation times out.
        This prevents connection timeout from rolling back all traces.
        """
        if not self.chat:
            return

        try:
            await self.db.commit()
            await self._log_event(
                AgentDebugLog.EVENT_INFO,
                "Trace checkpoint saved",
                {"sequence_at_checkpoint": self._sequence_number}
            )
            await self.db.commit()
        except Exception as e:
            # Log but don't fail - checkpoint is best-effort
            import logging
            logging.getLogger(__name__).warning(f"Checkpoint commit failed: {e}")

    def set_model(self, model_name: str, provider: str = None):
        """Set the model information for this chat."""
        if self.chat:
            self.chat.model_name = model_name
            self.chat.model_provider = provider

    def set_title(self, title: str):
        """Set a title/summary for this chat."""
        if self.chat:
            self.chat.title = title

    def set_tokens(self, input_tokens: int = None, output_tokens: int = None):
        """Update token usage."""
        if self.chat:
            if input_tokens is not None:
                self.chat.input_tokens = (self.chat.input_tokens or 0) + input_tokens
            if output_tokens is not None:
                self.chat.output_tokens = (self.chat.output_tokens or 0) + output_tokens
            if self.chat.input_tokens and self.chat.output_tokens:
                self.chat.total_tokens = self.chat.input_tokens + self.chat.output_tokens

    # =========================================================================
    # MESSAGE LOGGING
    # =========================================================================

    async def log_message(
        self,
        role: MessageRole,
        content: str = None,
        json_response: Dict[str, Any] = None,
        tool_call_id: str = None
    ) -> AgentMessage:
        """Log a message in the conversation."""
        if not self.chat:
            await self.start()

        self._sequence_number += 1

        message = AgentMessage(
            id=uuid.uuid4(),
            chat_id=self.chat.id,
            role=role,
            content=content,
            json_response=json_response,
            tool_call_id=tool_call_id,
            sequence_number=self._sequence_number,
        )
        self.db.add(message)
        await self.db.flush()

        return message

    async def log_user_message(self, content: str) -> AgentMessage:
        """Log a user message."""
        msg = await self.log_message(MessageRole.USER, content=content)

        # If the trace doesn't have a title yet, derive a compact one from the first user message.
        # This prevents Overlord traces from showing "Untitled" for durable sessions.
        if self.chat and not (self.chat.title or "").strip():
            candidate = re.sub(r"\s+", " ", (content or "").strip())
            if candidate:
                if len(candidate) > 72:
                    candidate = candidate[:69].rstrip() + "..."
                self.chat.title = candidate

        return msg

    async def log_assistant_message(
        self,
        content: str = None,
        json_response: Dict[str, Any] = None
    ) -> AgentMessage:
        """Log an assistant message."""
        return await self.log_message(
            MessageRole.ASSISTANT,
            content=content,
            json_response=json_response
        )

    async def log_system_message(self, content: str) -> AgentMessage:
        """Log a system message."""
        message = await self.log_message(MessageRole.SYSTEM, content=content)

        # Also log as a debug event
        await self._log_event(
            AgentDebugLog.EVENT_SYSTEM_PROMPT,
            "System prompt applied",
            {"content_preview": content[:200] if len(content) > 200 else content}
        )

        return message

    async def log_tool_response(
        self,
        tool_call_id: str,
        content: str
    ) -> AgentMessage:
        """Log a tool response message."""
        return await self.log_message(
            MessageRole.TOOL,
            content=content,
            tool_call_id=tool_call_id
        )

    # =========================================================================
    # TOOL CALL LOGGING
    # =========================================================================

    async def log_tool_call(
        self,
        name: str,
        arguments: Dict[str, Any] = None,
        tool_call_id: str = None,
        message_id: uuid.UUID = None
    ) -> AgentToolCall:
        """
        Log a tool call invocation.

        Returns the tool call object which should be completed later.
        """
        if not self.chat:
            await self.start()

        # If no message_id provided, create a placeholder assistant message
        if not message_id:
            msg = await self.log_assistant_message(f"Calling tool: {name}")
            message_id = msg.id

        tool_call = AgentToolCall(
            id=uuid.uuid4(),
            message_id=message_id,
            tool_call_id=tool_call_id or str(uuid.uuid4()),
            name=name,
            arguments=arguments,
            status=ToolCallStatus.PENDING,
        )
        self.db.add(tool_call)
        await self.db.flush()

        # Log debug event
        await AgentDebugLog.log_tool_call(
            self.db,
            self.chat.id,
            message_id,
            name,
            tool_call.tool_call_id,
            arguments or {}
        )

        return tool_call

    async def start_tool_call(self, tool_call: AgentToolCall):
        """Mark a tool call as started (executing)."""
        tool_call.start()
        await self.db.flush()

    async def complete_tool_call(
        self,
        tool_call: AgentToolCall,
        output: Any = None,
        error: str = None
    ):
        """Mark a tool call as completed."""
        tool_call.complete(output=output, error=error)
        await self.db.flush()

        # Log debug event
        await AgentDebugLog.log_tool_result(
            self.db,
            self.chat.id,
            tool_call.name,
            tool_call.tool_call_id,
            output,
            tool_call.duration_ms
        )

    async def log_tool_execution(
        self,
        name: str,
        arguments: Dict[str, Any],
        output: Any,
        duration_ms: int = None,
        tool_call_id: str = None,
    ) -> AgentToolCall:
        """
        Log a complete tool execution (call + result) in one go.

        Use this when you have all the information at once.
        """
        tool_call = await self.log_tool_call(
            name,
            arguments=arguments,
            tool_call_id=tool_call_id
        )
        tool_call.status = ToolCallStatus.COMPLETED
        tool_call.output_data = output
        tool_call.started_at = tool_call.created_at
        tool_call.completed_at = datetime.utcnow()
        tool_call.duration_ms = duration_ms

        await self.db.flush()

        # Log result event
        await AgentDebugLog.log_tool_result(
            self.db,
            self.chat.id,
            name,
            tool_call.tool_call_id,
            output,
            duration_ms
        )

        return tool_call

    # =========================================================================
    # DEBUG EVENT LOGGING
    # =========================================================================

    async def _log_event(
        self,
        event_type: str,
        message: str,
        data: Dict[str, Any] = None,
        severity: DebugSeverity = DebugSeverity.INFO,
        message_id: uuid.UUID = None
    ) -> AgentDebugLog:
        """Internal method to log a debug event."""
        if not self.chat:
            await self.start()

        log = AgentDebugLog(
            id=uuid.uuid4(),
            chat_id=self.chat.id,
            message_id=message_id,
            event_type=event_type,
            severity=severity,
            message=message,
            data=data,
        )
        self.db.add(log)
        await self.db.flush()
        return log

    async def log_info(self, message: str, data: Dict[str, Any] = None):
        """Log an info event."""
        return await self._log_event(
            AgentDebugLog.EVENT_INFO,
            message,
            data,
            DebugSeverity.INFO
        )

    async def log_warning(self, message: str, data: Dict[str, Any] = None):
        """Log a warning event."""
        return await self._log_event(
            AgentDebugLog.EVENT_WARNING,
            message,
            data,
            DebugSeverity.WARN
        )

    async def log_error(self, message: str, data: Dict[str, Any] = None):
        """Log an error event."""
        return await self._log_event(
            AgentDebugLog.EVENT_ERROR,
            message,
            data,
            DebugSeverity.ERROR
        )

    async def log_context_loaded(self, context_type: str, data: Dict[str, Any] = None):
        """Log when context is loaded (e.g., business profile, user preferences)."""
        return await self._log_event(
            AgentDebugLog.EVENT_CONTEXT_LOADED,
            f"Loaded context: {context_type}",
            data,
            DebugSeverity.INFO
        )

    async def log_routing(self, route: str, reason: str = None):
        """Log a routing decision."""
        return await self._log_event(
            AgentDebugLog.EVENT_ROUTING,
            f"Routed to: {route}",
            {"route": route, "reason": reason},
            DebugSeverity.INFO
        )

    async def log_validation(self, field: str, valid: bool, message: str = None):
        """Log a validation event."""
        return await self._log_event(
            AgentDebugLog.EVENT_VALIDATION,
            f"Validation {'passed' if valid else 'failed'}: {field}",
            {"field": field, "valid": valid, "message": message},
            DebugSeverity.INFO if valid else DebugSeverity.WARN
        )

    async def log_stream_start(self, model: str = None):
        """Log when streaming starts."""
        return await self._log_event(
            AgentDebugLog.EVENT_STREAM_START,
            "Stream started",
            {"model": model or self.chat.model_name},
            DebugSeverity.INFO
        )

    async def log_stream_end(self, tokens_streamed: int = None):
        """Log when streaming ends."""
        return await self._log_event(
            AgentDebugLog.EVENT_STREAM_END,
            "Stream ended",
            {"tokens_streamed": tokens_streamed},
            DebugSeverity.INFO
        )

    # =========================================================================
    # WORKER PIPELINE LOGGING
    # =========================================================================

    async def log_task_leased(self, task_id: str, task_type: str, confidence: float = None):
        """Log when worker leases a task."""
        return await self._log_event(
            AgentDebugLog.EVENT_TASK_LEASED,
            f"Task leased: {task_type}",
            {"task_id": task_id, "task_type": task_type, "confidence": confidence},
            DebugSeverity.INFO
        )

    async def log_task_released(self, reason: str = None):
        """Log when task is released back to queue."""
        return await self._log_event(
            AgentDebugLog.EVENT_TASK_RELEASED,
            f"Task released: {reason or 'unknown'}",
            {"reason": reason},
            DebugSeverity.WARN
        )

    async def log_prompt_loaded(self, prompt_key: str, version: int = None, source: str = "database"):
        """Log when a prompt is loaded from database or seed files."""
        return await self._log_event(
            AgentDebugLog.EVENT_PROMPT_LOADED,
            f"Prompt loaded: {prompt_key}",
            {"prompt_key": prompt_key, "version": version, "source": source},
            DebugSeverity.INFO
        )

    async def log_prompt_rendered(self, prompt_key: str, variables: Dict[str, Any] = None):
        """Log when prompt variables are rendered."""
        # Truncate variable values for storage
        safe_vars = {}
        if variables:
            for k, v in variables.items():
                str_v = str(v)
                safe_vars[k] = str_v[:100] if len(str_v) > 100 else str_v
        return await self._log_event(
            AgentDebugLog.EVENT_PROMPT_RENDERED,
            f"Prompt rendered: {prompt_key}",
            {"prompt_key": prompt_key, "variables": safe_vars},
            DebugSeverity.INFO
        )

    async def log_cookies_loaded(self, cookie_count: int, domains: list = None):
        """Log when browser cookies are loaded from database."""
        return await self._log_event(
            AgentDebugLog.EVENT_COOKIES_LOADED,
            f"Loaded {cookie_count} cookies",
            {"cookie_count": cookie_count, "domains": domains or []},
            DebugSeverity.INFO
        )

    async def log_browser_started(self, task_description_preview: str = None):
        """Log when browser container execution starts."""
        return await self._log_event(
            AgentDebugLog.EVENT_BROWSER_STARTED,
            "Browser container started",
            {"task_preview": task_description_preview[:200] if task_description_preview else None},
            DebugSeverity.INFO
        )

    async def log_browser_step(self, step_number: int, action: str, details: Dict[str, Any] = None):
        """Log individual browser action steps."""
        return await self._log_event(
            AgentDebugLog.EVENT_BROWSER_STEP,
            f"Step {step_number}: {action}",
            {"step": step_number, "action": action, **(details or {})},
            DebugSeverity.INFO
        )

    async def log_browser_completed(self, success: bool, history_count: int = None, duration_ms: int = None):
        """Log when browser execution completes."""
        return await self._log_event(
            AgentDebugLog.EVENT_BROWSER_COMPLETED,
            f"Browser {'completed' if success else 'failed'}",
            {"success": success, "history_count": history_count, "duration_ms": duration_ms},
            DebugSeverity.INFO if success else DebugSeverity.ERROR
        )

    async def log_llm_request(self, model: str, provider: str = None, prompt_preview: str = None):
        """Log when LLM API call is made."""
        # Best-effort: store model/provider on the chat for later analytics.
        try:
            self.set_model(model, provider=provider)
        except Exception:
            pass
        return await self._log_event(
            AgentDebugLog.EVENT_LLM_REQUEST,
            f"LLM request: {model}",
            {"model": model, "provider": provider, "prompt_preview": prompt_preview[:200] if prompt_preview else None},
            DebugSeverity.INFO
        )

    async def log_llm_response(self, model: str, input_tokens: int = None, output_tokens: int = None, duration_ms: int = None):
        """Log LLM API response received."""
        # Record usage totals on the chat (so the Admin Traces UI can show tokens/cost).
        try:
            self.set_tokens(input_tokens=input_tokens, output_tokens=output_tokens)
        except Exception:
            pass

        return await self._log_event(
            AgentDebugLog.EVENT_LLM_RESPONSE,
            f"LLM response: {model}",
            {"model": model, "input_tokens": input_tokens, "output_tokens": output_tokens, "duration_ms": duration_ms},
            DebugSeverity.INFO
        )

    async def log_result_processed(self, result_type: str, data: Dict[str, Any] = None):
        """Log when research result is processed."""
        return await self._log_event(
            AgentDebugLog.EVENT_RESULT_PROCESSED,
            f"Result processed: {result_type}",
            {"result_type": result_type, **(data or {})},
            DebugSeverity.INFO
        )

    async def log_confidence_updated(self, old_confidence: float, new_confidence: float, reason: str = None):
        """Log when task confidence score changes."""
        return await self._log_event(
            AgentDebugLog.EVENT_CONFIDENCE_UPDATED,
            f"Confidence: {old_confidence:.2f} → {new_confidence:.2f}",
            {"old_confidence": old_confidence, "new_confidence": new_confidence, "reason": reason},
            DebugSeverity.INFO
        )

    async def log_task_completed(self, task_id: str, final_confidence: float = None, research_notes: str = None):
        """Log when task execution completes successfully."""
        return await self._log_event(
            AgentDebugLog.EVENT_TASK_COMPLETED,
            "Task completed",
            {"task_id": task_id, "final_confidence": final_confidence, "research_notes": research_notes[:500] if research_notes else None},
            DebugSeverity.INFO
        )

    async def log_task_failed(self, task_id: str, error: str, stage: str = None):
        """Log when task execution fails."""
        return await self._log_event(
            AgentDebugLog.EVENT_TASK_FAILED,
            f"Task failed: {error[:100]}",
            {"task_id": task_id, "error": error, "stage": stage},
            DebugSeverity.ERROR
        )

    async def log_reauth_needed(self, domains: list = None, reason: str = None):
        """Log when session needs re-authentication."""
        return await self._log_event(
            AgentDebugLog.EVENT_REAUTH_NEEDED,
            "Re-authentication required",
            {"domains": domains, "reason": reason},
            DebugSeverity.WARN
        )


# =========================================================================
# QUERY FUNCTIONS
# =========================================================================

async def get_chat_trace(db: AsyncSession, chat_id: uuid.UUID) -> Optional[AgentChat]:
    """Get a chat trace by ID with all relationships loaded."""
    stmt = select(AgentChat).where(AgentChat.id == chat_id)
    result = await db.execute(stmt)
    return result.scalar_one_or_none()


async def get_task_traces(db: AsyncSession, task_id: uuid.UUID) -> List[AgentChat]:
    """Get all chat traces for a task."""
    stmt = (
        select(AgentChat)
        .where(AgentChat.task_id == task_id)
        .order_by(AgentChat.created_at.desc())
    )
    result = await db.execute(stmt)
    return list(result.scalars().all())


async def get_recent_traces(
    db: AsyncSession,
    limit: int = 50,
    business_profile_id: uuid.UUID = None,
    status: str = None
) -> List[AgentChat]:
    """Get recent chat traces with optional filters."""
    stmt = select(AgentChat).order_by(AgentChat.created_at.desc()).limit(limit)

    if business_profile_id:
        stmt = stmt.where(AgentChat.business_profile_id == business_profile_id)
    if status:
        stmt = stmt.where(AgentChat.status == status)

    result = await db.execute(stmt)
    return list(result.scalars().all())


async def get_chat_messages(db: AsyncSession, chat_id: uuid.UUID) -> List[AgentMessage]:
    """Get all messages for a chat ordered by sequence."""
    stmt = (
        select(AgentMessage)
        .where(AgentMessage.chat_id == chat_id)
        .order_by(AgentMessage.sequence_number)
    )
    result = await db.execute(stmt)
    return list(result.scalars().all())


async def get_chat_tool_calls(db: AsyncSession, chat_id: uuid.UUID) -> List[AgentToolCall]:
    """Get all tool calls for a chat via its messages."""
    # First get message IDs
    msg_stmt = select(AgentMessage.id).where(AgentMessage.chat_id == chat_id)
    msg_result = await db.execute(msg_stmt)
    message_ids = [row[0] for row in msg_result.all()]

    if not message_ids:
        return []

    stmt = (
        select(AgentToolCall)
        .where(AgentToolCall.message_id.in_(message_ids))
        .order_by(AgentToolCall.created_at)
    )
    result = await db.execute(stmt)
    return list(result.scalars().all())


async def get_chat_debug_logs(
    db: AsyncSession,
    chat_id: uuid.UUID,
    event_type: str = None,
    severity: DebugSeverity = None
) -> List[AgentDebugLog]:
    """Get debug logs for a chat with optional filters."""
    stmt = (
        select(AgentDebugLog)
        .where(AgentDebugLog.chat_id == chat_id)
        .order_by(AgentDebugLog.created_at)
    )

    if event_type:
        stmt = stmt.where(AgentDebugLog.event_type == event_type)
    if severity:
        stmt = stmt.where(AgentDebugLog.severity == severity)

    result = await db.execute(stmt)
    return list(result.scalars().all())


# =========================================================================
# CONVENIENCE CONTEXT MANAGER
# =========================================================================

@asynccontextmanager
async def trace_chat(
    db: AsyncSession,
    *,
    task_id: uuid.UUID = None,
    business_profile_id: uuid.UUID = None,
    context_type: str = None,
    prompt_key: str = None,
    prompt_version: int = None,
    business_operation_domain: str = None,
    business_operation_type: str = None,
    business_operation_thread_type: str = None,
    business_operation_month_key: str = None,
    business_operation_mode_context: str = None,
    created_by: uuid.UUID = None,
):
    """
    Convenience context manager for chat tracing.

    Usage:
        async with trace_chat(db, task_id=task.id, context_type="browser_research") as trace:
            trace.set_model("gpt-4o", "openai")
            await trace.log_user_message("Search for invoices...")
    """
    logger = ChatTraceLogger(
        db,
        task_id=task_id,
        business_profile_id=business_profile_id,
        context_type=context_type,
        prompt_key=prompt_key,
        prompt_version=prompt_version,
        business_operation_domain=business_operation_domain,
        business_operation_type=business_operation_type,
        business_operation_thread_type=business_operation_thread_type,
        business_operation_month_key=business_operation_month_key,
        business_operation_mode_context=business_operation_mode_context,
        created_by=created_by,
    )
    try:
        await logger.start()
        yield logger
    except Exception as e:
        await logger.complete(success=False, error=str(e))
        raise
    else:
        await logger.complete(success=True)
