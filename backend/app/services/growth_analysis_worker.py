"""
Growth Analysis Worker Service

Processes demand signals using OpenCode + Playbook context to generate:
- Pain point extraction and ICP matching
- Intent scoring (0-100)
- Draft responses using playbook language
- Competitor intelligence
- Content opportunities
- Trend analysis

All operations are traced via context type: growth_analysis
"""
import asyncio
import logging
from datetime import datetime
from types import SimpleNamespace
from typing import Any, Dict, List, Optional
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload

from app.core.database import get_async_session
from app.models.growth import (
    DemandSignal,
    GrowthAnalysisConfig,
    GrowthAnalysisTask,
    GrowthInsight,
    GrowthICP,
    GrowthPlaybook,
    GrowthProject,
    AnalysisAction,
    AnalysisStep,
    QueueStatus,
)
from app.services.opencode_adapter import OpenCodeAdapter
from app.services.trace_logger import ChatTraceLogger

logger = logging.getLogger(__name__)

# Trace context type
GROWTH_ANALYSIS_CONTEXT = "growth_analysis"

# Analysis steps for UI progress
ANALYSIS_STEPS = [
    AnalysisStep.LOADING_CONTEXT,
    AnalysisStep.LOADING_PLAYBOOK,
    AnalysisStep.ANALYZING,
    AnalysisStep.GENERATING_RESPONSE,
    AnalysisStep.STORING,
    AnalysisStep.COMPLETED,
]


# =============================================================================
# ANALYSIS CONFIG HELPERS
# =============================================================================

async def get_analysis_config(
    session: AsyncSession,
    project_id: UUID,
) -> Optional[GrowthAnalysisConfig]:
    """Get analysis config for a project, or None if not configured."""
    result = await session.execute(
        select(GrowthAnalysisConfig).where(GrowthAnalysisConfig.project_id == project_id)
    )
    return result.scalar_one_or_none()


async def get_or_create_analysis_config(
    session: AsyncSession,
    project_id: UUID,
) -> GrowthAnalysisConfig:
    """Get or create default analysis config for a project."""
    config = await get_analysis_config(session, project_id)
    if config:
        return config

    project_result = await session.execute(
        select(GrowthProject.business_profile_id).where(GrowthProject.id == project_id)
    )
    project_business_profile_id = project_result.scalar_one_or_none()

    # Create default config
    config = GrowthAnalysisConfig(
        business_profile_id=project_business_profile_id,
        project_id=project_id,
        enabled=True,
        min_engagement_score=0,
        analyze_pain_points=True,
        analyze_competitors=True,
        analyze_trends=True,
        generate_responses=True,
        use_playbook=True,
    )
    session.add(config)
    await session.flush()
    return config


def _default_realtime_config(use_playbook: bool) -> Any:
    """
    Build an in-memory fallback config for realtime analysis.

    This is used when a signal has no project/config yet so new radar captures
    still get analyzed without requiring manual setup first.
    """
    return SimpleNamespace(
        enabled=True,
        min_engagement_score=0,
        required_keywords=[],
        excluded_keywords=[],
        analyze_pain_points=True,
        analyze_competitors=True,
        analyze_trends=True,
        generate_responses=True,
        use_playbook=use_playbook,
        playbook_id=None,
        model_name="MiniMaxAI/MiniMax-M2.5-fast",
        temperature=0.7,
        max_tokens=4096,
    )


async def should_analyze_signal(
    config: GrowthAnalysisConfig,
    signal: DemandSignal,
) -> bool:
    """Check if a signal should be analyzed based on config rules."""
    if not config.enabled:
        return False

    # Check engagement threshold
    if signal.score is not None and signal.score < config.min_engagement_score:
        logger.debug(f"Signal {signal.id} below engagement threshold ({signal.score} < {config.min_engagement_score})")
        return False

    # Check required keywords (if any)
    if config.required_keywords:
        content_lower = (signal.content or "").lower() + " " + (signal.title or "").lower()
        if not any(kw.lower() in content_lower for kw in config.required_keywords):
            logger.debug(f"Signal {signal.id} missing required keywords")
            return False

    # Check excluded keywords
    if config.excluded_keywords:
        content_lower = (signal.content or "").lower() + " " + (signal.title or "").lower()
        if any(kw.lower() in content_lower for kw in config.excluded_keywords):
            logger.debug(f"Signal {signal.id} contains excluded keywords")
            return False

    return True


# =============================================================================
# PLAYBOOK CONTEXT BUILDER
# =============================================================================

async def build_playbook_context(
    session: AsyncSession,
    project_id: UUID,
    config: GrowthAnalysisConfig,
) -> Optional[Dict[str, Any]]:
    """
    Build playbook context for analysis prompt.

    Returns None if no playbook is available.
    """
    if not config.use_playbook:
        return None

    # Get playbook (from config override or project's ICP)
    playbook_id = config.playbook_id
    playbook = None
    icp = None

    if playbook_id:
        result = await session.execute(
            select(GrowthPlaybook)
            .options(selectinload(GrowthPlaybook.icp))
            .where(GrowthPlaybook.id == playbook_id)
        )
        playbook = result.scalar_one_or_none()
        if playbook:
            icp = playbook.icp

    # If no playbook configured, try to find one via project's ICPs
    if not playbook:
        # Get any active ICP for this project that has a playbook
        result = await session.execute(
            select(GrowthPlaybook)
            .join(GrowthICP)
            .where(GrowthICP.is_active.is_(True))
            .order_by(GrowthPlaybook.created_at.desc())
            .limit(1)
        )
        playbook = result.scalar_one_or_none()
        if playbook:
            result = await session.execute(
                select(GrowthICP).where(GrowthICP.id == playbook.icp_id)
            )
            icp = result.scalar_one_or_none()

    if not playbook:
        logger.info(f"No playbook found for project {project_id}")
        return None

    # Build context dict
    context = {
        "playbook_id": str(playbook.id),
        "playbook_name": playbook.name,
        "positioning_statement": playbook.positioning_statement,
        "tagline": playbook.tagline,
        "value_props": playbook.value_props or [],
        "objection_handlers": playbook.objection_handlers or {},
        "discovery_questions": playbook.discovery_questions or [],
        "competitive_matrix": playbook.competitive_matrix or {},
        "proof_points": playbook.proof_points or [],
    }

    if icp:
        context.update({
            "icp_id": str(icp.id),
            "icp_name": icp.name,
            "icp_description": icp.description,
            "trigger_signals": icp.trigger_signals or [],
            "industries": icp.industries or [],
            "titles": icp.titles or [],
            "company_sizes": icp.company_sizes or [],
        })

    return context


# =============================================================================
# PROMPT BUILDER
# =============================================================================

def build_analysis_prompt(
    signal: DemandSignal,
    playbook_context: Optional[Dict[str, Any]],
    config: GrowthAnalysisConfig,
) -> str:
    """Build the full analysis prompt for OpenCode."""

    # Build signal content
    signal_content = ""
    if signal.title:
        signal_content += f"**Title:** {signal.title}\n\n"
    if signal.content:
        signal_content += f"**Post:**\n{signal.content}\n\n"

    # Include top comments if available
    if signal.comments:
        signal_content += "**Top Comments:**\n"
        for i, comment in enumerate(signal.comments[:5]):  # Top 5 comments
            author = comment.get("author", "anonymous")
            text = comment.get("text", "")
            score = comment.get("score", "")
            signal_content += f"- [{author}] ({score} pts): {text[:200]}{'...' if len(text) > 200 else ''}\n"

    # Build the prompt
    prompt_parts = [
        "You are a Growth Intelligence Analyst. Analyze this demand signal and return structured insights.",
        "",
        "## Signal Information",
        f"**Source:** {signal.source}",
        f"**Author:** {signal.author or 'anonymous'}",
        f"**Engagement:** {signal.score or 0} upvotes, {signal.num_comments or 0} comments",
        f"**Posted:** {signal.posted_ago or 'unknown'}",
        "",
        "## Content",
        signal_content,
    ]

    # Add playbook context if available
    if playbook_context:
        prompt_parts.extend([
            "",
            "## Playbook Context (Use for response drafting)",
            f"**Target ICP:** {playbook_context.get('icp_name', 'Not specified')}",
            f"**Positioning:** {playbook_context.get('positioning_statement', 'Not specified')}",
            "",
            "**Value Propositions:**",
        ])
        for vp in playbook_context.get("value_props", [])[:3]:
            if isinstance(vp, dict):
                prompt_parts.append(f"- {vp.get('headline', '')}: {vp.get('description', '')}")
            else:
                prompt_parts.append(f"- {vp}")

        prompt_parts.extend([
            "",
            "**ICP Trigger Signals (pain points we look for):**",
        ])
        for trigger in playbook_context.get("trigger_signals", [])[:5]:
            prompt_parts.append(f"- {trigger}")

        if playbook_context.get("objection_handlers"):
            prompt_parts.extend([
                "",
                "**Objection Handlers:**",
            ])
            for obj, handler in list(playbook_context.get("objection_handlers", {}).items())[:3]:
                prompt_parts.append(f"- \"{obj}\": {handler[:100]}...")

    # Add analysis instructions
    prompt_parts.extend([
        "",
        "## Analysis Tasks",
        "",
        "1. **Pain Points** - Extract pain points, match to ICP triggers if applicable",
        "2. **Intent Score** (0-100) - How likely is this person to buy?",
        "3. **Recommended Action** - respond / qualify / monitor / ignore",
    ])

    if config.generate_responses:
        prompt_parts.append("4. **Draft Response** - If action is 'respond', write a helpful, non-salesy response")

    if config.analyze_competitors:
        prompt_parts.append("5. **Competitor Mentions** - Note any competitors and sentiment")

    if config.analyze_trends:
        prompt_parts.append("6. **Trend Tags** - 3-5 tags for clustering")

    prompt_parts.extend([
        "",
        "## Output Format",
        "",
        "Return ONLY valid JSON (no markdown, no explanation) in this structure:",
        """```json
{
  "intent_score": 65,
  "recommended_action": "respond",
  "action_rationale": "Why this action was chosen",
  "pain_points": [
    {"pain": "...", "matched_trigger": "...", "severity": "high", "icp_match": true}
  ],
  "suggested_response": "Helpful response text...",
  "response_platform": "reddit",
  "response_rationale": "Why this response approach",
  "competitor_mentions": [
    {"competitor": "Name", "sentiment": "negative", "context": "...", "positioning_advice": "..."}
  ],
  "content_opportunities": [
    {"topic": "...", "format": "blog_post", "urgency": "high"}
  ],
  "trend_tags": ["tag1", "tag2", "tag3"]
}
```""",
    ])

    return "\n".join(prompt_parts)


# =============================================================================
# ANALYSIS EXECUTION
# =============================================================================

async def analyze_signal(
    session: AsyncSession,
    signal: DemandSignal,
    config: GrowthAnalysisConfig,
    task: Optional[GrowthAnalysisTask] = None,
    trace: Optional[ChatTraceLogger] = None,
) -> Optional[GrowthInsight]:
    """
    Analyze a single signal and create an insight.

    Args:
        session: Database session
        signal: Signal to analyze
        config: Analysis configuration
        task: Optional task for progress tracking
        trace: Optional trace logger

    Returns:
        GrowthInsight if successful, None otherwise
    """
    start_time = datetime.utcnow()

    async def update_step(step: AnalysisStep, message: str = None):
        """Update task progress."""
        if task:
            task.current_step = step.value
            task.step_message = message
            if step in ANALYSIS_STEPS:
                idx = ANALYSIS_STEPS.index(step)
                task.completed_steps = [s.value for s in ANALYSIS_STEPS[:idx]]
            await session.flush()
        if trace:
            await trace.log_info(f"Step: {step.value}", {"message": message})

    try:
        # Step 1: Load context
        await update_step(AnalysisStep.LOADING_CONTEXT, "Loading signal context")

        # Step 2: Load playbook
        await update_step(AnalysisStep.LOADING_PLAYBOOK, "Loading playbook context")

        playbook_context = await build_playbook_context(session, signal.project_id, config)
        playbook_id = playbook_context.get("playbook_id") if playbook_context else None

        # Step 3: Build and send to OpenCode
        await update_step(AnalysisStep.ANALYZING, "Analyzing with AI...")

        prompt = build_analysis_prompt(signal, playbook_context, config)

        analysis_data: Optional[Dict[str, Any]] = None
        model_used: Optional[str] = None
        tokens_used: Optional[int] = None

        # Primary path: OpenCode. Fallback path: runtime LLM.
        try:
            adapter = OpenCodeAdapter(model=config.model_name)  # None = auto-select best model
            result = await adapter.run(prompt)

            if not result.success:
                raise RuntimeError(result.error or "OpenCode analysis failed")

            analysis_data = adapter.parse_json_output(result.output)
            model_used = result.model_used
            tokens_used = result.tokens_used

            if not analysis_data:
                raise RuntimeError(
                    f"OpenCode returned non-JSON output for signal {signal.id}: {str(result.output)[:160]}"
                )
        except Exception as opencode_error:
            fallback_reason = str(opencode_error)
            logger.warning(
                "OpenCode analysis unavailable, falling back to runtime LLM for signal %s: %s",
                signal.id,
                fallback_reason,
            )

            from app.services.growth_llm import get_growth_llm

            # Use the GrowthLLM default model for fallback. Project analysis config
            # model names (e.g. anthropic/*) are tuned for OpenCode, not runtime adapters.
            fallback_client = get_growth_llm()
            fallback_result = await fallback_client.generate(
                prompt=prompt,
                system_prompt=(
                    "You are a GTM signal analyst. "
                    "Return only valid JSON matching the schema requested in the prompt."
                ),
                temperature=config.temperature,
                max_tokens=config.max_tokens,
                response_format="json",
            )

            if not fallback_result.get("success"):
                fallback_error = (
                    fallback_result.get("message")
                    or fallback_result.get("error")
                    or fallback_reason
                )
                logger.error("Fallback analysis failed for signal %s: %s", signal.id, fallback_error)
                if task:
                    task.current_step = AnalysisStep.FAILED.value
                    task.error_message = fallback_error
                    await session.flush()
                return None

            fallback_content = fallback_result.get("content")
            if isinstance(fallback_content, dict):
                analysis_data = fallback_content
            else:
                analysis_data = {
                    "intent_score": 50,
                    "recommended_action": "monitor",
                    "action_rationale": "Fallback analysis returned non-JSON payload",
                    "raw_output": str(fallback_content),
                }

            model_used = fallback_result.get("model")
            usage = fallback_result.get("usage") or {}
            if isinstance(usage, dict):
                tokens_used_raw = usage.get("total_tokens") or usage.get("total")
                if isinstance(tokens_used_raw, int):
                    tokens_used = tokens_used_raw

        # Step 4: Generate response (already included in analysis)
        await update_step(AnalysisStep.GENERATING_RESPONSE, "Processing response draft")

        # Step 5: Store insight
        await update_step(AnalysisStep.STORING, "Saving insights")

        # Calculate duration
        duration_ms = int((datetime.utcnow() - start_time).total_seconds() * 1000)

        # Create insight
        insight = GrowthInsight(
            business_profile_id=signal.business_profile_id,
            signal_id=signal.id,
            project_id=signal.project_id,
            intent_score=analysis_data.get("intent_score", 0),
            recommended_action=analysis_data.get("recommended_action", AnalysisAction.MONITOR.value),
            action_rationale=analysis_data.get("action_rationale"),
            pain_points=analysis_data.get("pain_points", []),
            suggested_response=analysis_data.get("suggested_response"),
            response_platform=analysis_data.get("response_platform", signal.source),
            response_rationale=analysis_data.get("response_rationale"),
            competitor_mentions=analysis_data.get("competitor_mentions", []),
            content_opportunities=analysis_data.get("content_opportunities", []),
            trend_tags=analysis_data.get("trend_tags", []),
            playbook_used=playbook_context is not None,
            playbook_id=UUID(playbook_id) if playbook_id else None,
            model_used=model_used,
            tokens_used=tokens_used,
            analysis_duration_ms=duration_ms,
            raw_analysis=analysis_data,
            status=AnalysisStep.COMPLETED.value,
        )

        session.add(insight)
        await session.flush()

        # Update task
        if task:
            task.current_step = AnalysisStep.COMPLETED.value
            task.insight_id = insight.id
            task.completed_at = datetime.utcnow()
            await session.flush()

        await update_step(AnalysisStep.COMPLETED, f"Analysis complete - Intent: {insight.intent_score}")

        logger.info(f"Created insight {insight.id} for signal {signal.id} (intent: {insight.intent_score})")
        return insight

    except Exception as e:
        logger.exception(f"Analysis failed for signal {signal.id}: {e}")
        if task:
            task.current_step = AnalysisStep.FAILED.value
            task.error_message = str(e)
            await session.flush()
        if trace:
            await trace.log_error(f"Analysis failed: {e}")
        return None


def build_signal_content(signal: DemandSignal) -> str:
    """Build signal content string for display."""
    parts = []
    if signal.title:
        parts.append(f"Title: {signal.title}")
    if signal.content:
        parts.append(f"Content: {signal.content}")
    if signal.comments:
        parts.append(f"Comments: {len(signal.comments)} total")
    return "\n".join(parts)


# =============================================================================
# BATCH ANALYSIS
# =============================================================================

async def analyze_signals(
    session: AsyncSession,
    signals: List[DemandSignal],
    config: Optional[GrowthAnalysisConfig] = None,
) -> List[GrowthInsight]:
    """
    Analyze multiple signals.

    Args:
        session: Database session
        signals: List of signals to analyze
        config: Optional config (will fetch per project if not provided)

    Returns:
        List of created insights
    """
    insights = []

    for signal in signals:
        if not signal.project_id:
            logger.warning(f"Signal {signal.id} has no project_id, skipping")
            continue

        # Get or create config for this signal's project
        # Auto-create default config if none exists (enables manual analysis without setup)
        signal_config = config
        if not signal_config:
            signal_config = await get_or_create_analysis_config(session, signal.project_id)
            logger.info(f"Using analysis config for project {signal.project_id}: enabled={signal_config.enabled}")

        # Check if signal should be analyzed
        if not await should_analyze_signal(signal_config, signal):
            continue

        # Check if already analyzed
        existing = await session.execute(
            select(GrowthInsight).where(GrowthInsight.signal_id == signal.id)
        )
        if existing.scalar_one_or_none():
            logger.debug(f"Signal {signal.id} already analyzed, skipping")
            continue

        # Create task for progress tracking
        task = GrowthAnalysisTask(
            business_profile_id=signal.business_profile_id,
            signal_id=signal.id,
            project_id=signal.project_id,
            current_step=AnalysisStep.QUEUED.value,
            started_at=datetime.utcnow(),
        )
        session.add(task)
        await session.flush()

        # Analyze
        insight = await analyze_signal(session, signal, signal_config, task)
        if insight:
            insights.append(insight)

        # Small delay between analyses to avoid rate limiting
        await asyncio.sleep(0.5)

    await session.commit()
    return insights


async def trigger_analysis_for_signals(
    signal_ids: List[UUID],
) -> Dict[str, Any]:
    """
    Trigger analysis for specific signals.

    Called from API endpoint or after signal extraction.
    """
    async with get_async_session() as session:
        # Create trace
        trace = ChatTraceLogger(
            session,
            context_type=GROWTH_ANALYSIS_CONTEXT,
            prompt_key="batch_analysis",
        )

        try:
            await trace.start()
            trace.set_title(f"Analyze {len(signal_ids)} signals")

            # Load signals
            result = await session.execute(
                select(DemandSignal).where(DemandSignal.id.in_(signal_ids))
            )
            signals = result.scalars().all()

            await trace.log_info(f"Starting analysis for {len(signals)} signals")

            # Analyze
            insights = await analyze_signals(session, signals)

            await trace.log_info(f"Analysis complete: {len(insights)} insights created")
            await trace.complete(success=True)

            return {
                "success": True,
                "signals_analyzed": len(signals),
                "insights_created": len(insights),
                "insight_ids": [str(i.id) for i in insights],
            }

        except Exception as e:
            logger.exception(f"Batch analysis failed: {e}")
            await trace.log_error(f"Batch analysis failed: {e}")
            await trace.complete(success=False, error=str(e))
            return {
                "success": False,
                "error": str(e),
            }


# =============================================================================
# REAL-TIME ANALYSIS TRIGGER
# =============================================================================

async def trigger_realtime_analysis(
    signal: DemandSignal,
    session: AsyncSession,
) -> Optional[GrowthInsight]:
    """
    Trigger real-time analysis for a newly captured signal.

    Called from growth_worker.py after parse_and_store_signals().
    """
    # Skip duplicate work when a signal already has an insight.
    existing = await session.execute(
        select(GrowthInsight).where(GrowthInsight.signal_id == signal.id)
    )
    existing_insight = existing.scalar_one_or_none()
    if existing_insight:
        return existing_insight

    # Resolve config. Auto-create default project config when possible.
    if signal.project_id:
        config = await get_or_create_analysis_config(session, signal.project_id)
    else:
        # No project is attached yet; run with safe defaults and without playbook
        # enrichment so radar signals still get AI analysis.
        config = _default_realtime_config(False)

    if not config.enabled:
        return None

    # Check if should analyze under current rules
    if not await should_analyze_signal(config, signal):
        return None

    # Create progress task for UI status
    task = GrowthAnalysisTask(
        business_profile_id=signal.business_profile_id,
        signal_id=signal.id,
        project_id=signal.project_id,
        status=QueueStatus.PROCESSING.value,
        current_step=AnalysisStep.QUEUED.value,
        started_at=datetime.utcnow(),
    )
    session.add(task)
    await session.flush()

    # Analyze
    insight = await analyze_signal(session, signal, config, task)

    # Realtime path does not go through queue worker, so we finalize queue status here.
    if insight:
        task.status = QueueStatus.COMPLETED.value
        task.current_step = AnalysisStep.COMPLETED.value
        task.insight_id = insight.id
        task.completed_at = datetime.utcnow()
    else:
        task.status = QueueStatus.FAILED.value
        task.current_step = AnalysisStep.FAILED.value
        task.completed_at = datetime.utcnow()
        if not task.error_message:
            task.error_message = "Analysis returned no insight"
    await session.flush()

    return insight
