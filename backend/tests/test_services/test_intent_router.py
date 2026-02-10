"""Tests for durable sessions service - unit tests with mocking."""
import pytest
from uuid import uuid4
from datetime import datetime


class TestDurableSessionEventTypes:
    """Test DurableSessionEventTypes enum."""

    def test_event_types_exist(self):
        """Verify all event types are defined."""
        from app.services.durable_sessions import DurableSessionEventTypes
        
        assert DurableSessionEventTypes.TASK_LEASED == "TASK_LEASED"
        assert DurableSessionEventTypes.MODE_SELECTED == "MODE_SELECTED"
        assert DurableSessionEventTypes.PLAN_CREATED == "PLAN_CREATED"
        assert DurableSessionEventTypes.STEP_STARTED == "STEP_STARTED"
        assert DurableSessionEventTypes.STEP_COMPLETED == "STEP_COMPLETED"
        assert DurableSessionEventTypes.CHECKPOINT_CREATED == "CHECKPOINT_CREATED"
        assert DurableSessionEventTypes.HUMAN_ACTION == "HUMAN_ACTION"
        assert DurableSessionEventTypes.TASK_STATUS_CHANGED == "TASK_STATUS_CHANGED"

    def test_all_event_types_defined(self):
        """Test that all expected event types exist."""
        from app.services.durable_sessions import DurableSessionEventTypes
        
        expected_types = [
            "TASK_LEASED", "MODE_SELECTED", "PLAN_CREATED",
            "STEP_STARTED", "STEP_COMPLETED", "STEP_SKIPPED", "STEP_FAILED",
            "CHECKPOINT_CREATED", "SUBSTEP_STARTED", "SUBSTEP_COMPLETED",
            "CONTEXT_REQUESTED", "CONTEXT_PROVIDED", "CONTEXT_DECLINED",
            "BROWSER_EXECUTION_STARTED", "BROWSER_EXECUTION_COMPLETED",
            "GRADUATION_ATTEMPTED", "GRADUATION_COMPLETED", "GRADUATION_FAILED",
            "HUMAN_ACTION", "TASK_STATUS_CHANGED"
        ]
        
        for event_type in expected_types:
            assert hasattr(DurableSessionEventTypes, event_type)


class TestIntentRouter:
    """Test IntentRouter class - unit tests."""

    def test_intent_router_init(self):
        """Test IntentRouter initialization."""
        from app.services.intent_router import IntentRouter
        
        router = IntentRouter()
        assert router.cache_ttl_hours == 24

    def test_default_classification(self):
        """Test default classification on error."""
        from app.services.intent_router import IntentRouter
        
        router = IntentRouter()
        result = router._default_classification("test message")

        assert result.intent_type == "question"
        assert result.confidence == 0.5
        assert result.requires_confirmation is False

    def test_compute_cache_key(self):
        """Test cache key computation."""
        from app.services.intent_router import IntentRouter
        
        router = IntentRouter()
        key1 = router._compute_cache_key("test message", None)
        key2 = router._compute_cache_key("test message", None)
        key3 = router._compute_cache_key("different message", None)

        assert key1 == key2
        assert key3 != key1
        assert len(key1) == 32

    def test_parse_classification_valid(self):
        """Test parsing valid classification response."""
        from app.services.intent_router import IntentRouter
        
        router = IntentRouter()
        result = router._parse_classification({
            "intent_type": "browser_action",
            "confidence": 0.85,
            "action_type": "web_search",
            "parameters": {"query": "test"},
            "reasoning": "User asked to search",
            "requires_confirmation": False
        })

        assert result.intent_type == "browser_action"
        assert result.confidence == 0.85
        assert result.action_type == "web_search"

    def test_parse_classification_low_confidence(self):
        """Test low confidence defaults to question."""
        from app.services.intent_router import IntentRouter
        
        router = IntentRouter()
        result = router._parse_classification({
            "intent_type": "browser_action",
            "confidence": 0.4,
            "action_type": "web_search"
        })

        assert result.intent_type == "question"

    def test_parse_classification_invalid_type(self):
        """Test invalid intent type defaults to question."""
        from app.services.intent_router import IntentRouter
        
        router = IntentRouter()
        result = router._parse_classification({
            "intent_type": "invalid_type",
            "confidence": 0.9
        })

        assert result.intent_type == "question"
        assert result.confidence == 0.5


class TestActionCategory:
    """Test ActionCategory enum."""

    def test_action_category_values(self):
        """Verify action categories are defined."""
        from app.services.intent_router import ActionCategory
        
        assert ActionCategory.WEB_SEARCH.value == "web_search"
        assert ActionCategory.RESEARCH_TOPIC.value == "research_topic"
        assert ActionCategory.SEND_EMAIL.value == "send_email"
        assert ActionCategory.GENERATE_SCRIPT.value == "generate_script"
        assert ActionCategory.UPDATE_LEAD.value == "update_lead"


class TestGetActionCategory:
    """Test get_action_category function."""

    def test_get_action_category_browser(self):
        """Test browser action category detection."""
        from app.services.intent_router import get_action_category
        
        assert get_action_category("web_search") == "browser_action"
        assert get_action_category("research_company") == "browser_action"
        assert get_action_category("send_email") == "browser_action"

    def test_get_action_category_code(self):
        """Test code action category detection."""
        from app.services.intent_router import get_action_category
        
        assert get_action_category("generate_script") == "code_action"
        assert get_action_category("run_code") == "code_action"

    def test_get_action_category_data(self):
        """Test data action category detection."""
        from app.services.intent_router import get_action_category
        
        assert get_action_category("update_lead") == "data_action"
        assert get_action_category("create_artifact") == "data_action"

    def test_get_action_category_default(self):
        """Test default (question) category."""
        from app.services.intent_router import get_action_category

        assert get_action_category("unknown_action") == "question"
        assert get_action_category("analyze") == "question"


class TestIntentClassification:
    """Test IntentClassification dataclass."""

    def test_intent_classification_creation(self):
        """Test IntentClassification creation."""
        from app.services.intent_router import IntentClassification

        classification = IntentClassification(
            intent_type="browser_action",
            confidence=0.85,
            action_type="web_search",
            parameters={"query": "test"},
            reasoning="User asked to search",
            requires_confirmation=False,
            suggested_response=None
        )

        assert classification.intent_type == "browser_action"
        assert classification.confidence == 0.85
        assert classification.action_type == "web_search"


class TestIntentRouterCache:
    """Test IntentRouter cache-related methods."""

    def test_compute_cache_key_with_attachments(self):
        """Test cache key with attachments."""
        from app.services.intent_router import IntentRouter

        router = IntentRouter()
        attachments = [{"type": "lead", "name": "test.csv"}]
        key = router._compute_cache_key("Search for companies", attachments)

        assert len(key) == 32

    def test_compute_cache_key_different_attachments(self):
        """Test cache key differs for different attachment types."""
        from app.services.intent_router import IntentRouter

        router = IntentRouter()
        key1 = router._compute_cache_key("message", [{"type": "lead"}])
        key2 = router._compute_cache_key("message", [{"type": "signal"}])

        assert key1 != key2

    def test_parse_classification_string_response(self):
        """Test parsing JSON string response."""
        from app.services.intent_router import IntentRouter

        router = IntentRouter()
        import json
        content = json.dumps({"intent_type": "browser_action", "confidence": 0.9})
        result = router._parse_classification(content)

        assert result.intent_type == "browser_action"

    def test_parse_classification_missing_fields(self):
        """Test parsing with missing fields uses defaults."""
        from app.services.intent_router import IntentRouter

        router = IntentRouter()
        result = router._parse_classification({})

        assert result.intent_type == "question"
        assert result.confidence == 0.5
        assert result.parameters == {}

    def test_parse_classification_string_invalid_json(self):
        """Test parsing invalid JSON string."""
        from app.services.intent_router import IntentRouter

        router = IntentRouter()
        result = router._parse_classification("not valid json {")

        assert result.intent_type == "question"


class TestIntentRouterPromptBuilder:
    """Test IntentRouter prompt building."""

    def test_build_prompt_basic(self):
        """Test basic prompt building."""
        from app.services.intent_router import IntentRouter

        router = IntentRouter()
        prompt = router._build_classification_prompt(
            "Find AI companies",
            None,
            None,
            None
        )

        assert "Find AI companies" in prompt

    def test_build_prompt_with_conversation_history(self):
        """Test prompt with conversation history."""
        from app.services.intent_router import IntentRouter

        router = IntentRouter()
        history = [
            {"role": "user", "content": "Previous message"},
            {"role": "assistant", "content": "I can help with that"}
        ]
        prompt = router._build_classification_prompt(
            "Find AI companies",
            None,
            history,
            None
        )

        assert "Previous message" in prompt

    def test_build_prompt_with_session_context(self):
        """Test prompt with session context."""
        from app.services.intent_router import IntentRouter

        router = IntentRouter()
        context = {
            "attached_leads": [{"email": "test@test.com"}],
            "code_variables": {"x": 1},
            "browser_state": {"current_page": "google.com"}
        }
        prompt = router._build_classification_prompt(
            "Export leads",
            None,
            None,
            context
        )

        assert "leads" in prompt

    def test_build_prompt_with_attachments(self):
        """Test prompt with attachments."""
        from app.services.intent_router import IntentRouter

        router = IntentRouter()
        attachments = [
            {"type": "lead", "name": "leads.csv", "content": '{"email": "test@test.com", "company_name": "ACME"}'}
        ]
        prompt = router._build_classification_prompt(
            "Analyze these leads",
            attachments,
            None,
            None
        )

        assert "leads.csv" in prompt
        assert "ACME" in prompt

    def test_build_prompt_with_signal_attachment(self):
        """Test prompt with signal attachment."""
        from app.services.intent_router import IntentRouter

        router = IntentRouter()
        attachments = [
            {"type": "signal", "name": "signal.json", "content": '{"platform": "Twitter", "content": "Great post!"}'}
        ]
        prompt = router._build_classification_prompt(
            "Check this signal",
            attachments,
            None,
            None
        )

        assert "signal.json" in prompt
        assert "Twitter" in prompt

    def test_build_prompt_with_attachment_invalid_json(self):
        """Test prompt with attachment containing invalid JSON."""
        from app.services.intent_router import IntentRouter

        router = IntentRouter()
        attachments = [
            {"type": "lead", "name": "leads.csv", "content": "not valid json at all"}
        ]
        prompt = router._build_classification_prompt(
            "Analyze these leads",
            attachments,
            None,
            None
        )

        assert "leads.csv" in prompt

    def test_build_prompt_with_history_truncation(self):
        """Test prompt truncates long history."""
        from app.services.intent_router import IntentRouter

        router = IntentRouter()
        history = [
            {"role": "user", "content": "A" * 500}
        ]
        prompt = router._build_classification_prompt(
            "Current request",
            None,
            history,
            None
        )

        assert "Current request" in prompt