"""
LLM-based Intent Router for Auto Mode

Classifies user messages into intents:
- question: Information/analysis request
- browser_action: Web automation task  
- code_action: Code generation/execution
- data_action: Database modification

Uses LLM for smart classification with context awareness.
"""
import logging
import json
import hashlib
from typing import Any, Dict, List, Optional, Tuple
from datetime import datetime, timedelta
from dataclasses import dataclass
from enum import Enum

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.services.growth_llm import get_growth_llm
from app.models.agent_session import AgentIntentCache, IntentType

logger = logging.getLogger(__name__)


# =============================================================================
# INTENT CLASSIFICATION TYPES
# =============================================================================

@dataclass
class IntentClassification:
    """Result of intent classification."""
    intent_type: str  # IntentType value
    confidence: float  # 0.0 - 1.0
    action_type: Optional[str]  # Specific action if not a question
    parameters: Dict[str, Any]  # Extracted parameters
    reasoning: str  # Why this classification
    requires_confirmation: bool  # Should we ask user to confirm?
    suggested_response: Optional[str]  # For questions, the answer


class ActionCategory(str, Enum):
    """Categories of actions that can be performed."""
    # Browser actions - Web search
    WEB_SEARCH = "web_search"
    RESEARCH_TOPIC = "research_topic"
    FIND_INFORMATION = "find_information"
    CHECK_EMAIL = "check_email"
    BROWSE_WEB = "browse_web"
    # Browser actions - Social
    SEND_LINKEDIN_MESSAGE = "send_linkedin_message"
    SEND_EMAIL = "send_email"
    RESEARCH_COMPANY = "research_company"
    RESEARCH_PERSON = "research_person"
    SCRAPE_WEBSITE = "scrape_website"
    FILL_FORM = "fill_form"
    
    # Code actions
    GENERATE_SCRIPT = "generate_script"
    RUN_CODE = "run_code"
    ANALYZE_DATA = "analyze_data"
    EXPORT_DATA = "export_data"
    TRANSFORM_DATA = "transform_data"
    
    # Data actions
    UPDATE_LEAD = "update_lead"
    CREATE_LEAD = "create_lead"
    UPDATE_SIGNAL = "update_signal"
    CREATE_ARTIFACT = "create_artifact"
    UPDATE_PLAYBOOK = "update_playbook"


# =============================================================================
# SYSTEM PROMPT FOR INTENT CLASSIFICATION
# =============================================================================

INTENT_ROUTER_SYSTEM_PROMPT = """You are an intent classifier for a Growth Engine assistant that helps with B2B sales, marketing, and general productivity.

Your job is to analyze user messages and classify them into one of these intent types:

INTENT TYPES:
1. "question" - User is asking for information about attached files, analysis of uploaded data, or advice
   Examples: "What does this lead do?", "Analyze this attachment", "Explain this code"
   NOTE: Use this ONLY when user is asking about data they have already provided/attached

2. "browser_action" - User wants to perform web tasks (search, navigate, scrape, automate)
   Examples:
   - "Search for AI hackathon" → browser_action (web search)
   - "Find information about Black Forest Lab" → browser_action (web research)
   - "Look up the latest news on OpenAI" → browser_action (web search)
   - "Send them a LinkedIn message" → browser_action (social automation)
   - "Research their company website" → browser_action (web research)
   - "Check my email for hackathon invites" → browser_action (email access)
   - "Go to reddit and find posts about X" → browser_action (web navigation)

3. "code_action" - User wants to generate or execute code/scripts for data processing
   Examples: "Write a script to export leads", "Calculate conversion rates", "Transform this CSV"

4. "data_action" - User wants to modify data in THIS SYSTEM (leads, signals, playbooks)
   Examples: "Update this lead's stage", "Create a new artifact", "Mark this signal as qualified"

KEY DETECTION RULES:
- "search", "find", "look up", "google", "research" + any topic → browser_action
- "check email", "find email", "search inbox" → browser_action
- "go to", "open", "navigate to" + website/platform → browser_action
- "send message", "reach out", "post", "reply" → browser_action
- "script", "code", "calculate", "analyze data", "process file" → code_action
- "update", "change", "set", "mark as", "create lead" → data_action
- Asking about attached/uploaded content only → question

IMPORTANT:
- If user wants to SEARCH THE WEB for anything → browser_action (not question!)
- If user wants to ACCESS EMAIL or any web service → browser_action
- Default to "question" ONLY if user is asking about already-provided data
- For ambiguous requests that COULD involve web search, prefer browser_action
- Extract relevant parameters (search_query, target_url, platform, etc.)

Return your analysis as JSON:
{
  "intent_type": "question" | "browser_action" | "code_action" | "data_action",
  "confidence": 0.0-1.0,
  "action_type": "specific_action or null for questions",
  "parameters": {
    "target_name": "extracted name if mentioned",
    "target_company": "extracted company if mentioned",
    "message_content": "if user provided message text",
    "code_task": "description of code task if applicable",
    "data_field": "field to update if data_action",
    "data_value": "new value if data_action"
  },
  "reasoning": "brief explanation of why this classification",
  "requires_confirmation": true/false,
  "suggested_response": "if question, provide a helpful response outline"
}"""


# =============================================================================
# INTENT ROUTER CLASS
# =============================================================================

class IntentRouter:
    """
    LLM-based intent router with caching.
    
    Classifies user messages into intents and extracts action parameters.
    Uses caching to reduce LLM calls for similar messages.
    """
    
    def __init__(self, db_session: Optional[AsyncSession] = None):
        self.llm = get_growth_llm()
        self.db = db_session
        self.cache_ttl_hours = 24  # Cache entries expire after 24 hours
    
    async def classify(
        self,
        message: str,
        attachments: Optional[List[Dict[str, Any]]] = None,
        conversation_history: Optional[List[Dict[str, str]]] = None,
        session_context: Optional[Dict[str, Any]] = None,
    ) -> IntentClassification:
        """
        Classify a user message into an intent.
        
        Args:
            message: The user's message text
            attachments: List of attachments (leads, signals, etc.)
            conversation_history: Previous messages for context
            session_context: Accumulated session context
            
        Returns:
            IntentClassification with type, confidence, and parameters
        """
        # Check cache first
        cache_key = self._compute_cache_key(message, attachments)
        cached = await self._get_from_cache(cache_key)
        if cached:
            logger.info(f"Intent cache hit: {cached.intent_type}")
            return cached
        
        # Build the classification prompt
        prompt = self._build_classification_prompt(
            message, attachments, conversation_history, session_context
        )
        
        # Call LLM
        try:
            result = await self.llm.generate(
                prompt=prompt,
                system_prompt=INTENT_ROUTER_SYSTEM_PROMPT,
                temperature=0.3,  # Low temperature for consistent classification
                max_tokens=1024,
                response_format="json",
            )
            
            if not result.get("success"):
                logger.warning(f"Intent classification failed: {result.get('error')}")
                return self._default_classification(message)
            
            # Parse the response
            classification = self._parse_classification(result.get("content", {}))
            
            # Cache the result
            await self._save_to_cache(cache_key, classification)
            
            logger.info(f"Intent classified: {classification.intent_type} (confidence: {classification.confidence})")
            return classification
            
        except Exception as e:
            logger.exception(f"Intent classification error: {e}")
            return self._default_classification(message)
    
    def _build_classification_prompt(
        self,
        message: str,
        attachments: Optional[List[Dict[str, Any]]],
        conversation_history: Optional[List[Dict[str, str]]],
        session_context: Optional[Dict[str, Any]],
    ) -> str:
        """Build the prompt for intent classification."""
        
        prompt_parts = [f"USER MESSAGE:\n{message}"]
        
        # Add attachment context
        if attachments:
            attachment_desc = []
            for att in attachments:
                att_type = att.get("type", "unknown")
                att_name = att.get("name", "unnamed")
                attachment_desc.append(f"- {att_type}: {att_name}")
                
                # Add relevant details based on type
                if att.get("content"):
                    try:
                        content = json.loads(att["content"]) if isinstance(att["content"], str) else att["content"]
                        if att_type == "lead":
                            attachment_desc.append(f"  Email: {content.get('email', 'N/A')}")
                            attachment_desc.append(f"  Company: {content.get('company_name', 'N/A')}")
                            attachment_desc.append(f"  LinkedIn: {content.get('linkedin_url', 'N/A')}")
                        elif att_type == "signal":
                            attachment_desc.append(f"  Platform: {content.get('platform', 'N/A')}")
                            attachment_desc.append(f"  Content: {str(content.get('content', ''))[:200]}")
                    except:
                        pass
            
            prompt_parts.append(f"\nATTACHMENTS:\n" + "\n".join(attachment_desc))
        
        # Add conversation context (last 3 messages)
        if conversation_history:
            recent = conversation_history[-3:]
            history_text = []
            for msg in recent:
                role = msg.get("role", "user")
                content = msg.get("content", "")[:200]
                history_text.append(f"{role}: {content}")
            prompt_parts.append(f"\nRECENT CONVERSATION:\n" + "\n".join(history_text))
        
        # Add session context
        if session_context:
            context_items = []
            if session_context.get("attached_leads"):
                context_items.append(f"Previously attached leads: {len(session_context['attached_leads'])}")
            if session_context.get("code_variables"):
                context_items.append(f"Code session has variables: {list(session_context['code_variables'].keys())}")
            if session_context.get("browser_state"):
                context_items.append(f"Browser state: {session_context['browser_state'].get('current_page', 'none')}")
            
            if context_items:
                prompt_parts.append(f"\nSESSION CONTEXT:\n" + "\n".join(context_items))
        
        prompt_parts.append("\nClassify the user's intent based on the above context.")
        
        return "\n".join(prompt_parts)
    
    def _parse_classification(self, content: Any) -> IntentClassification:
        """Parse LLM response into IntentClassification."""
        
        # Handle string response (parse JSON)
        if isinstance(content, str):
            try:
                content = json.loads(content)
            except json.JSONDecodeError:
                return self._default_classification("")
        
        # Extract fields with defaults
        intent_type = content.get("intent_type", "question")
        confidence = float(content.get("confidence", 0.5))
        
        # Validate intent type
        valid_intents = [e.value for e in IntentType]
        if intent_type not in valid_intents:
            intent_type = "question"
            confidence = 0.5
        
        # If confidence is low, default to question
        if confidence < 0.6:
            intent_type = "question"
        
        return IntentClassification(
            intent_type=intent_type,
            confidence=confidence,
            action_type=content.get("action_type"),
            parameters=content.get("parameters", {}),
            reasoning=content.get("reasoning", ""),
            requires_confirmation=content.get("requires_confirmation", intent_type != "question"),
            suggested_response=content.get("suggested_response"),
        )
    
    def _default_classification(self, message: str) -> IntentClassification:
        """Return default classification (question) when LLM fails."""
        return IntentClassification(
            intent_type="question",
            confidence=0.5,
            action_type=None,
            parameters={},
            reasoning="Default classification due to processing error",
            requires_confirmation=False,
            suggested_response=None,
        )
    
    def _compute_cache_key(
        self,
        message: str,
        attachments: Optional[List[Dict[str, Any]]],
    ) -> str:
        """Compute a cache key for the message + attachments."""
        # Normalize message
        normalized_msg = message.lower().strip()
        
        # Add attachment types (not full content)
        attachment_types = []
        if attachments:
            for att in attachments:
                attachment_types.append(att.get("type", "unknown"))
        
        # Create fingerprint
        fingerprint_input = f"{normalized_msg}|{','.join(sorted(attachment_types))}"
        return hashlib.sha256(fingerprint_input.encode()).hexdigest()[:32]
    
    async def _get_from_cache(self, cache_key: str) -> Optional[IntentClassification]:
        """Try to get classification from cache."""
        if not self.db:
            return None
        
        try:
            result = await self.db.execute(
                select(AgentIntentCache)
                .where(AgentIntentCache.message_fingerprint == cache_key)
                .where(AgentIntentCache.expires_at > datetime.utcnow())
            )
            cached = result.scalar_one_or_none()
            
            if cached:
                # Update hit count
                cached.hit_count += 1
                cached.last_hit_at = datetime.utcnow()
                
                return IntentClassification(
                    intent_type=cached.intent_type,
                    confidence=cached.confidence,
                    action_type=cached.action_type,
                    parameters={},  # Don't cache parameters (they may vary)
                    reasoning="Cached classification",
                    requires_confirmation=cached.intent_type != "question",
                    suggested_response=None,
                )
            
            return None
        except Exception as e:
            logger.warning(f"Cache lookup failed: {e}")
            return None
    
    async def _save_to_cache(self, cache_key: str, classification: IntentClassification):
        """Save classification to cache."""
        if not self.db:
            return
        
        try:
            # Check if already exists
            result = await self.db.execute(
                select(AgentIntentCache)
                .where(AgentIntentCache.message_fingerprint == cache_key)
            )
            existing = result.scalar_one_or_none()
            
            if existing:
                # Update existing
                existing.intent_type = classification.intent_type
                existing.action_type = classification.action_type
                existing.confidence = classification.confidence
                existing.expires_at = datetime.utcnow() + timedelta(hours=self.cache_ttl_hours)
            else:
                # Create new
                cache_entry = AgentIntentCache(
                    message_fingerprint=cache_key,
                    intent_type=classification.intent_type,
                    action_type=classification.action_type,
                    confidence=classification.confidence,
                    expires_at=datetime.utcnow() + timedelta(hours=self.cache_ttl_hours),
                )
                self.db.add(cache_entry)
            
            await self.db.flush()
        except Exception as e:
            logger.warning(f"Cache save failed: {e}")


# =============================================================================
# HELPER FUNCTIONS
# =============================================================================

async def classify_intent(
    message: str,
    attachments: Optional[List[Dict[str, Any]]] = None,
    conversation_history: Optional[List[Dict[str, str]]] = None,
    session_context: Optional[Dict[str, Any]] = None,
    db_session: Optional[AsyncSession] = None,
) -> IntentClassification:
    """
    Convenience function to classify intent.
    
    Args:
        message: User message to classify
        attachments: Optional list of attachments
        conversation_history: Optional conversation context
        session_context: Optional accumulated session context
        db_session: Optional database session for caching
        
    Returns:
        IntentClassification with type, confidence, and parameters
    """
    router = IntentRouter(db_session)
    return await router.classify(
        message=message,
        attachments=attachments,
        conversation_history=conversation_history,
        session_context=session_context,
    )


def get_action_category(action_type: str) -> str:
    """Get the category (browser/code/data) for an action type."""
    browser_actions = [
        # Web search and research
        "web_search", "search", "google_search", "find_information",
        "research_company", "research_person", "research_topic",
        # Social and messaging
        "send_linkedin_message", "send_email", "send_twitter_dm",
        "post_linkedin", "post_twitter", "reply_to_thread",
        # Web navigation and scraping
        "scrape_website", "fill_form", "navigate", "check_email",
        "access_website", "browse_web",
    ]
    
    code_actions = [
        "generate_script", "run_code", "analyze_data", 
        "export_data", "transform_data",
    ]
    
    data_actions = [
        "update_lead", "create_lead", "update_signal", 
        "create_artifact", "update_playbook", "qualify_signal", "dismiss_signal",
    ]
    
    if action_type in browser_actions:
        return "browser_action"
    elif action_type in code_actions:
        return "code_action"
    elif action_type in data_actions:
        return "data_action"
    else:
        return "question"
