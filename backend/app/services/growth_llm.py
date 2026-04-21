"""
Growth Engine LLM Service

Provides LLM-powered content generation for the Growth Engine via the shared
HybrIE inference router.
"""
import os
import json
import logging
from typing import Any, Dict, Optional

from app.core.config import settings
from app.services.inference.router import (
    InferenceRequest,
    get_inference_router,
)
from app.services.llm_runtime import (
    RuntimeCompletionRequest,
    RuntimeStreamRequest,
    get_runtime_adapter,
    to_legacy_stream_chunk,
)

logger = logging.getLogger(__name__)

# =============================================================================
# HybrIE configuration
# =============================================================================

DEFAULT_CLOUD_CHAT_MODEL = "MiniMaxAI/MiniMax-M2.5-fast"
DEFAULT_LOCAL_CHAT_MODEL = "Qwen/Qwen3-4B-Instruct-2507"
HYBRIE_VISION_MODEL = "Qwen/Qwen2.5-VL-72B-Instruct"
DEFAULT_MAX_OUTPUT_TOKENS = 32_000


def _cloud_llm_credentials_present() -> bool:
    return any(
        str(os.getenv(key) or "").strip()
        for key in ("HYBRIE_API_KEY", "HYBRIE_CLOUD_API_KEY")
    )


def _default_chat_model() -> str:
    if _cloud_llm_credentials_present():
        return DEFAULT_CLOUD_CHAT_MODEL
    configured_base = str(getattr(settings, "ADAPTIVE_EXECUTION_BASE_MODEL_ID", "") or "").strip()
    return configured_base or DEFAULT_LOCAL_CHAT_MODEL


# =============================================================================
# LLM CLIENT
# =============================================================================

class GrowthLLMClient:
    """
    LLM client for Growth Engine content generation.
    Uses HybrIE unified inference endpoint via shared router.

    Supports two models:
    - Default (MiniMax M2.5 Fast): General chat and artifact generation
    - Vision (Qwen2.5-VL): Image understanding and multimodal tasks
    """

    def __init__(
        self,
        model: Optional[str] = None,
        vision_model: str = HYBRIE_VISION_MODEL,
        provider_hint: Optional[str] = None,
    ):
        self.model = str(model or _default_chat_model()).strip()
        self.vision_model = vision_model
        self.provider_hint = provider_hint
        self._runtime = get_runtime_adapter()
        self._router = get_inference_router()

    @staticmethod
    def _try_parse_json(content: Any) -> Any:
        if not isinstance(content, str):
            return content
        try:
            return json.loads(content)
        except json.JSONDecodeError:
            # Best effort for non-strict JSON in model output
            import re

            json_match = re.search(r'(\{[\s\S]*\}|\[[\s\S]*\])', content)
            if json_match:
                try:
                    return json.loads(json_match.group(1))
                except Exception:
                    return content
        return content

    def is_configured(self) -> bool:
        return self._runtime.is_configured()

    async def generate(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = DEFAULT_MAX_OUTPUT_TOKENS,
        response_format: Optional[str] = None,  # "json" for JSON mode
        *,
        model: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Generate content using the LLM.

        Args:
            prompt: The user prompt
            system_prompt: Optional system prompt for context
            temperature: Sampling temperature (0-1)
            max_tokens: Max output token cap (default 32000; set None to use provider default)
            response_format: Set to "json" for JSON mode

        Returns:
            Dict with 'success', 'content', and optionally 'error'
        """
        if not self.is_configured():
            return {
                "success": False,
                "error": "no_api_key",
                "message": (
                    "LLM runtime is not configured. Ensure runtime adapter dependencies and "
                    "HybrIE credentials are available."
                ),
            }
        response = await self._runtime.complete(
            RuntimeCompletionRequest(
                prompt=prompt,
                system_prompt=system_prompt,
                model=model or self.model,
                provider_hint=self.provider_hint,
                max_tokens=max_tokens,
                temperature=temperature,
                response_format=response_format,
                metadata=metadata or {},
            )
        )

        if not response.success:
            return {
                "success": False,
                "error": "api_error",
                "message": response.error or "API request failed",
                "details": response.error,
                "provider": response.provider,
                "model": response.model,
            }

        content = response.content
        if response_format == "json":
            content = self._try_parse_json(response.content)

        return {
            "success": True,
            "content": content,
            "model": response.model,
            "usage": response.usage,
            "provider": response.provider,
            "latency_ms": response.latency_ms,
        }

    async def generate_image_response(
        self,
        message: str,
        image_payload: Optional[Dict[str, Any]] = None,
        system_prompt: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: int = 4096,
        response_format: Optional[str] = None,
        *,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Alias kept for backward compatibility; delegates to analyze_image."""
        if not image_payload:
            return {
                "success": False,
                "error": "no_image",
                "message": "No image payload provided.",
            }
        image_url = image_payload.get("image_url") if isinstance(image_payload, dict) else None
        image_base64 = image_payload.get("image_base64") if isinstance(image_payload, dict) else None
        return await self.analyze_image(
            prompt=message,
            system_prompt=system_prompt,
            image_url=image_url,
            image_base64=image_base64,
            temperature=temperature,
            max_tokens=max_tokens,
            metadata=metadata,
        )


    async def analyze_image(
        self,
        prompt: str,
        image_url: Optional[str] = None,
        image_base64: Optional[str] = None,
        system_prompt: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: int = 4096,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Analyze an image using the vision model (Qwen2.5-VL).

        Args:
            prompt: The user prompt describing what to analyze
            image_url: URL of the image to analyze
            image_base64: Base64-encoded image data (alternative to URL)
            system_prompt: Optional system prompt for context
            temperature: Sampling temperature (0-1)
            max_tokens: Maximum tokens to generate

        Returns:
            Dict with 'success', 'content', and optionally 'error'
        """
        if not self.is_configured():
            return {
                "success": False,
                "error": "no_api_key",
                "message": "HybrIE is not configured.",
            }

        if not image_url and not image_base64:
            return {
                "success": False,
                "error": "no_image",
                "message": "Either image_url or image_base64 must be provided.",
            }

        # Build the content array with text and image
        content = []
        content.append({"type": "text", "text": prompt})

        if image_url:
            content.append({
                "type": "image_url",
                "image_url": {"url": image_url}
            })
        elif image_base64:
            # Detect image type from base64 header or default to jpeg
            if image_base64.startswith("/9j/"):
                media_type = "image/jpeg"
            elif image_base64.startswith("iVBOR"):
                media_type = "image/png"
            elif image_base64.startswith("R0lGO"):
                media_type = "image/gif"
            else:
                media_type = "image/jpeg"

            content.append({
                "type": "image_url",
                "image_url": {"url": f"data:{media_type};base64,{image_base64}"}
            })

        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": content})

        request = InferenceRequest(
            messages=messages,
            model_hint=self.vision_model,
            provider_hint=self.provider_hint,
            max_tokens=max_tokens,
            temperature=temperature,
            features=["vision"],
            metadata=metadata or {},
        )

        response = await self._router.chat(request)
        if not response.success:
            return {
                "success": False,
                "error": "api_error",
                "message": response.raw_error or "API request failed",
                "details": response.raw_error,
                "provider": response.provider,
                "model": response.model,
            }

        return {
            "success": True,
            "content": response.text,
            "model": response.model,
            "usage": response.usage,
            "provider": response.provider,
            "latency_ms": response.latency_ms,
        }

    async def generate_stream(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = DEFAULT_MAX_OUTPUT_TOKENS,
        *,
        model: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ):
        """
        Generate content using the LLM with streaming.

        Yields chunks of text as they're generated.

        Args:
            prompt: The user prompt
            system_prompt: Optional system prompt for context
            temperature: Sampling temperature (0-1)
            max_tokens: Max output token cap (default 32000; set None to use provider default)

        Yields:
            Dict with 'type' (content/done/error) and 'content' or 'error'
        """
        if not self.is_configured():
            yield {
                "type": "error",
                "error": (
                    "LLM runtime is not configured. Ensure runtime adapter dependencies and "
                    "HybrIE credentials are available."
                ),
            }
            return

        request = RuntimeStreamRequest(
            prompt=prompt,
            system_prompt=system_prompt,
            model=model or self.model,
            provider_hint=self.provider_hint,
            max_tokens=max_tokens,
            temperature=temperature,
            metadata=metadata or {},
        )

        async for event in self._runtime.stream(request):
            yield to_legacy_stream_chunk(event)


# =============================================================================
# SINGLETON INSTANCE
# =============================================================================

_llm_client: Optional[GrowthLLMClient] = None

def get_growth_llm() -> GrowthLLMClient:
    """Get or create the Growth LLM client singleton."""
    global _llm_client
    if _llm_client is None:
        _llm_client = GrowthLLMClient()
    return _llm_client


# =============================================================================
# ARTIFACT GENERATION PROMPTS
# =============================================================================

SYSTEM_PROMPT_ARTIFACT = """You are an expert B2B GTM (Go-to-Market) content strategist and copywriter.
You create high-converting sales and marketing content for SaaS companies.

Your writing style:
- Clear, concise, and professional
- Value-focused, not feature-focused
- Personalization-ready with {{variable}} placeholders
- Data-driven with specific metrics when possible
- Conversational but authoritative

Always output valid JSON when asked for structured content."""


def get_cold_email_prompt(
    playbook_context: Dict[str, Any],
    user_context: Optional[str] = None,
    lead_context: Optional[Dict[str, Any]] = None,
) -> str:
    """Generate prompt for cold email artifact, optionally personalized for a specific lead."""

    # Build lead personalization section if provided
    lead_section = ""
    personalization_note = "Use personalization placeholders: {{first_name}}, {{company}}, {{pain_point}}, {{sender_name}}"

    if lead_context:
        lead_section = f"""
**Target Lead (personalize for this specific person):**
- Name: {lead_context.get('name', 'Unknown')}
- Company: {lead_context.get('company', 'Unknown')}
- Title: {lead_context.get('title', 'Unknown')}
- Industry: {lead_context.get('industry', 'Unknown')}
- Company Size: {lead_context.get('company_size', 'Unknown')}
- Location: {lead_context.get('location', 'Unknown')}
- Recent Signals/Activity: {json.dumps(lead_context.get('signals', [])[:3], indent=2) if lead_context.get('signals') else 'None'}
- Notes: {lead_context.get('notes', 'None')}

IMPORTANT: Write the emails directly to {lead_context.get('name', 'this person').split()[0]} at {lead_context.get('company', 'their company')}.
Replace placeholders with actual values from the lead context above.
"""
        personalization_note = "Use the lead's actual name, company, and context - do NOT use generic placeholders"

    return f"""Create a high-converting cold email sequence for the following ICP and playbook:

**ICP/Playbook Details:**
- Name: {playbook_context.get('name', 'Finance Leader')}
- Positioning: {playbook_context.get('positioning_statement', 'We help finance teams automate their workflows')}
- Tagline: {playbook_context.get('tagline', 'Automate your month-end close')}
- Value Props: {json.dumps(playbook_context.get('value_props', []), indent=2)}
- Pain Points: {json.dumps(playbook_context.get('pain_points', []), indent=2)}
- Proof Points: {json.dumps(playbook_context.get('proof_points', []), indent=2)}
{lead_section}
**Additional Context:**
{user_context or 'None provided'}

**Requirements:**
- Create a 3-4 email sequence
- Each email should be under 150 words
- {personalization_note}
- Include subject lines for each email
- Include clear CTAs
- Space emails 2-4 days apart
- If lead signals are provided, reference them naturally in the outreach

Return as JSON with this structure:
{{
  "sequence_name": "string",
  "target_icp": "string",
  "target_lead": "string or null",
  "emails": [
    {{
      "day": number,
      "subject": "string",
      "body": "string (with line breaks as \\n)",
      "cta": "string"
    }}
  ],
  "best_practices": ["string"],
  "personalization_tips": ["string"]
}}"""


def get_linkedin_message_prompt(
    playbook_context: Dict[str, Any],
    user_context: Optional[str] = None,
    lead_context: Optional[Dict[str, Any]] = None,
) -> str:
    """Generate prompt for LinkedIn outreach sequence, optionally personalized for a specific lead."""

    # Build lead personalization section if provided
    lead_section = ""
    personalization_note = "Use placeholders: {{first_name}}, {{company}}, {{mutual_connection}}"

    if lead_context:
        lead_section = f"""
**Target Lead (personalize for this specific person):**
- Name: {lead_context.get('name', 'Unknown')}
- Company: {lead_context.get('company', 'Unknown')}
- Title: {lead_context.get('title', 'Unknown')}
- Industry: {lead_context.get('industry', 'Unknown')}
- LinkedIn URL: {lead_context.get('linkedin_url', 'Unknown')}
- Recent Signals/Activity: {json.dumps(lead_context.get('signals', [])[:3], indent=2) if lead_context.get('signals') else 'None'}
- Notes: {lead_context.get('notes', 'None')}

IMPORTANT: Write the messages directly to {lead_context.get('name', 'this person').split()[0]}.
Use their actual name, company, and any relevant signals. Make it feel personal, not templated.
"""
        personalization_note = "Use the lead's actual name and context - make it feel personal"

    return f"""Create a LinkedIn outreach sequence for the following ICP:

**ICP/Playbook Details:**
- Name: {playbook_context.get('name', 'Finance Leader')}
- Positioning: {playbook_context.get('positioning_statement', '')}
- Tagline: {playbook_context.get('tagline', '')}
- Value Props: {json.dumps(playbook_context.get('value_props', []), indent=2)}
- Pain Points: {json.dumps(playbook_context.get('pain_points', []), indent=2)}
{lead_section}
**Additional Context:**
{user_context or 'None provided'}

**Requirements:**
- Connection request message (max 300 characters)
- 2-3 follow-up messages after connection
- Keep messages conversational and human
- {personalization_note}
- Focus on starting a conversation, not selling
- If lead signals are provided, reference them to show you've done your research

Return as JSON:
{{
  "sequence_name": "string",
  "target_lead": "string or null",
  "connection_request": {{
    "message": "string (max 300 chars)",
    "note": "string"
  }},
  "followups": [
    {{
      "day": number,
      "message": "string",
      "purpose": "string"
    }}
  ],
  "tips": ["string"]
}}"""


def get_case_study_prompt(playbook_context: Dict[str, Any], user_context: Optional[str] = None, lead_context: Optional[Dict[str, Any]] = None) -> str:
    """Generate prompt for case study content."""
    return f"""Create a compelling case study outline for the following product/ICP:

**Product/Playbook Details:**
- Name: {playbook_context.get('name', '')}
- Positioning: {playbook_context.get('positioning_statement', '')}
- Value Props: {json.dumps(playbook_context.get('value_props', []), indent=2)}
- Proof Points: {json.dumps(playbook_context.get('proof_points', []), indent=2)}

**Additional Context:**
{user_context or 'Create a hypothetical but realistic case study'}

**Requirements:**
- Follow the Challenge → Solution → Results structure
- Include specific metrics (can be realistic estimates)
- Add quotes from the fictional customer
- Make it relevant to the target ICP
- Include implementation timeline

Return as JSON:
{{
  "title": "string",
  "subtitle": "string",
  "customer": {{
    "company": "string",
    "industry": "string",
    "size": "string",
    "contact_name": "string",
    "contact_title": "string"
  }},
  "challenge": {{
    "headline": "string",
    "pain_points": ["string"],
    "quote": "string"
  }},
  "solution": {{
    "headline": "string",
    "implementation": ["string"],
    "timeline": "string"
  }},
  "results": {{
    "headline": "string",
    "metrics": [
      {{"metric": "string", "value": "string", "context": "string"}}
    ],
    "quote": "string"
  }},
  "call_to_action": "string"
}}"""


def get_one_pager_prompt(playbook_context: Dict[str, Any], user_context: Optional[str] = None, lead_context: Optional[Dict[str, Any]] = None) -> str:
    """Generate prompt for sales one-pager."""
    return f"""Create a sales one-pager for the following product:

**Product/Playbook Details:**
- Name: {playbook_context.get('name', '')}
- Positioning: {playbook_context.get('positioning_statement', '')}
- Tagline: {playbook_context.get('tagline', '')}
- Value Props: {json.dumps(playbook_context.get('value_props', []), indent=2)}
- Proof Points: {json.dumps(playbook_context.get('proof_points', []), indent=2)}
- Objection Handlers: {json.dumps(playbook_context.get('objection_handlers', {}), indent=2)}

**Additional Context:**
{user_context or 'None provided'}

**Requirements:**
- Headline that captures attention
- 3 key benefits with supporting details
- Social proof elements
- Clear call to action
- Should fit on one page when formatted

Return as JSON:
{{
  "headline": "string",
  "subheadline": "string",
  "problem_statement": "string",
  "benefits": [
    {{
      "headline": "string",
      "description": "string",
      "metric": "string"
    }}
  ],
  "how_it_works": ["string"],
  "social_proof": {{
    "logos": ["string"],
    "stat": "string",
    "testimonial": "string"
  }},
  "differentiators": ["string"],
  "call_to_action": {{
    "headline": "string",
    "cta_text": "string",
    "contact_info": "string"
  }}
}}"""


def get_battlecard_prompt(playbook_context: Dict[str, Any], user_context: Optional[str] = None, lead_context: Optional[Dict[str, Any]] = None) -> str:
    """Generate prompt for competitive battlecard."""
    return f"""Create a competitive battlecard for sales reps:

**Our Product:**
- Name: {playbook_context.get('name', '')}
- Positioning: {playbook_context.get('positioning_statement', '')}
- Value Props: {json.dumps(playbook_context.get('value_props', []), indent=2)}
- Proof Points: {json.dumps(playbook_context.get('proof_points', []), indent=2)}

**Competitor Context:**
{user_context or 'Create a general competitive positioning against typical alternatives (spreadsheets, legacy software, other SaaS)'}

**Requirements:**
- Quick reference for sales calls
- Win themes and key differentiators
- Objection handling for common competitive objections
- Trap-setting questions to ask
- Land mines to avoid

Return as JSON:
{{
  "battlecard_title": "string",
  "quick_summary": "string",
  "our_strengths": ["string"],
  "competitor_weaknesses": ["string"],
  "win_themes": [
    {{"theme": "string", "talking_point": "string"}}
  ],
  "trap_setting_questions": [
    {{"question": "string", "why_it_helps": "string"}}
  ],
  "objection_handling": [
    {{"objection": "string", "response": "string"}}
  ],
  "land_mines": [
    {{"topic": "string", "how_to_handle": "string"}}
  ],
  "proof_points_to_use": ["string"]
}}"""


def get_demo_script_prompt(playbook_context: Dict[str, Any], user_context: Optional[str] = None, lead_context: Optional[Dict[str, Any]] = None) -> str:
    """Generate prompt for demo script."""
    return f"""Create a demo script for sales reps:

**Product/Playbook Details:**
- Name: {playbook_context.get('name', '')}
- Positioning: {playbook_context.get('positioning_statement', '')}
- Value Props: {json.dumps(playbook_context.get('value_props', []), indent=2)}
- Discovery Questions: {json.dumps(playbook_context.get('discovery_questions', []), indent=2)}
- Objection Handlers: {json.dumps(playbook_context.get('objection_handlers', {}), indent=2)}

**Additional Context:**
{user_context or 'Standard product demo for qualified leads'}

**Requirements:**
- 30-minute demo structure
- Opening/rapport building
- Discovery questions
- Demo flow with key features
- Objection handling
- Close/next steps

Return as JSON:
{{
  "title": "string",
  "total_duration_minutes": 30,
  "sections": [
    {{
      "name": "string",
      "duration_minutes": number,
      "objectives": ["string"],
      "talking_points": ["string"],
      "questions_to_ask": ["string"],
      "features_to_demo": ["string"],
      "transition": "string"
    }}
  ],
  "common_objections": [
    {{"objection": "string", "response": "string"}}
  ],
  "closing_questions": ["string"],
  "next_steps_options": ["string"]
}}"""


def get_blog_post_prompt(playbook_context: Dict[str, Any], user_context: Optional[str] = None, lead_context: Optional[Dict[str, Any]] = None) -> str:
    """Generate prompt for blog post content."""
    return f"""Create an SEO-optimized blog post outline for the following topic:

**Product Context:**
- Product Name: {playbook_context.get('name', '')}
- Positioning: {playbook_context.get('positioning_statement', '')}
- Target ICP Pain Points: {json.dumps(playbook_context.get('pain_points', []), indent=2)}

**Topic/Context:**
{user_context or 'Write about a pain point the target ICP experiences and how to solve it'}

**Requirements:**
- SEO-optimized title and meta description
- Engaging introduction
- 3-5 main sections with subheadings
- Include statistics and data points
- Soft product mention (not salesy)
- Strong call to action
- Target word count: 1500-2000 words

Return as JSON:
{{
  "title": "string",
  "meta_description": "string (150-160 chars)",
  "target_keywords": ["string"],
  "introduction": "string",
  "sections": [
    {{
      "heading": "string",
      "key_points": ["string"],
      "example_or_stat": "string"
    }}
  ],
  "product_mention": {{
    "placement": "string",
    "copy": "string"
  }},
  "conclusion": "string",
  "call_to_action": "string",
  "internal_links_suggested": ["string"]
}}"""


def get_roi_calculator_prompt(playbook_context: Dict[str, Any], user_context: Optional[str] = None, lead_context: Optional[Dict[str, Any]] = None) -> str:
    """Generate prompt for ROI calculator content."""
    return f"""Create an ROI calculator framework for sales conversations:

**Product Context:**
- Product Name: {playbook_context.get('name', '')}
- Value Props: {json.dumps(playbook_context.get('value_props', []), indent=2)}
- Proof Points: {json.dumps(playbook_context.get('proof_points', []), indent=2)}

**Additional Context:**
{user_context or 'Standard ROI calculation for enterprise customers'}

**Requirements:**
- Input variables the customer provides
- Calculation formulas
- Benchmark assumptions (with sources)
- Output metrics
- Talking points for presenting ROI

Return as JSON:
{{
  "calculator_name": "string",
  "introduction": "string",
  "input_variables": [
    {{
      "name": "string",
      "description": "string",
      "unit": "string",
      "default_value": number,
      "help_text": "string"
    }}
  ],
  "assumptions": [
    {{
      "name": "string",
      "value": "string",
      "source": "string"
    }}
  ],
  "calculations": [
    {{
      "name": "string",
      "formula": "string",
      "explanation": "string"
    }}
  ],
  "outputs": [
    {{
      "name": "string",
      "description": "string",
      "format": "string"
    }}
  ],
  "presenting_tips": ["string"],
  "objection_responses": [
    {{"question": "string", "response": "string"}}
  ]
}}"""


# =============================================================================
# ARTIFACT GENERATION FUNCTIONS
# =============================================================================

ARTIFACT_PROMPTS = {
    "cold_email": get_cold_email_prompt,
    "linkedin_message": get_linkedin_message_prompt,
    "case_study": get_case_study_prompt,
    "one_pager": get_one_pager_prompt,
    "battlecard": get_battlecard_prompt,
    "demo_script": get_demo_script_prompt,
    "blog_post": get_blog_post_prompt,
    "roi_calculator": get_roi_calculator_prompt,
}


async def generate_artifact_with_llm(
    artifact_type: str,
    playbook_context: Dict[str, Any],
    user_context: Optional[str] = None,
    lead_context: Optional[Dict[str, Any]] = None,
    llm_client: Optional[GrowthLLMClient] = None,
) -> Dict[str, Any]:
    """
    Generate artifact content using LLM.

    Args:
        artifact_type: Type of artifact (cold_email, linkedin_message, etc.)
        playbook_context: Dict with playbook/ICP data
        user_context: Optional additional context from user
        lead_context: Optional lead personalization data (name, company, title, signals)
        llm_client: Optional LLM client (uses singleton if not provided)

    Returns:
        Dict with generated content or error
    """
    client = llm_client or get_growth_llm()

    # Get the prompt generator for this artifact type
    prompt_fn = ARTIFACT_PROMPTS.get(artifact_type)

    if not prompt_fn:
        # Fallback to generic prompt
        lead_section = ""
        if lead_context:
            lead_section = f"""
**Lead Personalization:**
- Name: {lead_context.get('name', 'Unknown')}
- Company: {lead_context.get('company', 'Unknown')}
- Title: {lead_context.get('title', 'Unknown')}
- Industry: {lead_context.get('industry', 'Unknown')}
- Signals: {json.dumps(lead_context.get('signals', [])[:3], indent=2)}
"""
        prompt = f"""Create a {artifact_type.replace('_', ' ')} for the following context:

**Playbook Details:**
{json.dumps(playbook_context, indent=2)}
{lead_section}
**Additional Context:**
{user_context or 'None provided'}

Return as structured JSON appropriate for a {artifact_type}."""
    else:
        prompt = prompt_fn(playbook_context, user_context, lead_context)

    # Generate with LLM
    result = await client.generate(
        prompt=prompt,
        system_prompt=SYSTEM_PROMPT_ARTIFACT,
        temperature=0.7,
        max_tokens=4096,
        response_format="json",
    )

    if not result["success"]:
        return result

    return {
        "success": True,
        "artifact_type": artifact_type,
        "content": result["content"],
        "model": result.get("model"),
        "usage": result.get("usage"),
    }


# =============================================================================
# EXPERIMENT SIMULATION (OASIS-style)
# =============================================================================

SYSTEM_PROMPT_PERSONA = """You are simulating a specific buyer persona responding to sales/marketing content.
Stay in character and respond as this persona would realistically respond.
Be honest about whether the content would resonate with you or not.
Consider your pain points, goals, skepticism level, and communication preferences."""


async def simulate_persona_response(
    persona: Dict[str, Any],
    content: str,
    content_type: str,
    platform: str,
    llm_client: Optional[GrowthLLMClient] = None,
) -> Dict[str, Any]:
    """
    Simulate how a buyer persona would respond to content.

    Args:
        persona: Persona details (name, title, pain_points, goals, etc.)
        content: The content to evaluate
        content_type: Type of content (email, linkedin_message, etc.)
        platform: Platform context (linkedin, email, twitter)

    Returns:
        Dict with simulated response
    """
    client = llm_client or get_growth_llm()

    prompt = f"""You are {persona.get('name', 'a buyer persona')} with the following profile:

**Your Role:**
- Title: {persona.get('title', 'Finance Leader')}
- Company Context: {persona.get('company_context', 'Mid-size B2B company')}

**Your Pain Points:**
{json.dumps(persona.get('pain_points', []), indent=2)}

**Your Goals:**
{json.dumps(persona.get('goals', []), indent=2)}

**Your Communication Style:**
{persona.get('communication_style', 'Professional and direct')}

**Your Skepticism Level (1-10):**
{persona.get('skepticism_level', 5)}

---

You just received the following {content_type} on {platform}:

\"\"\"{content}\"\"\"

---

How would you respond? Consider:
1. Does this resonate with your pain points?
2. Is this the right tone for you?
3. Would you engage with this?
4. What would make this more compelling?

Return as JSON:
{{
  "response_type": "positive" | "negative" | "neutral",
  "would_engage": boolean,
  "reasoning": "string explaining your reaction",
  "specific_feedback": ["string"],
  "what_would_improve_it": ["string"],
  "simulated_reply": "string (if you would reply, what would you say?)"
}}"""

    result = await client.generate(
        prompt=prompt,
        system_prompt=SYSTEM_PROMPT_PERSONA,
        temperature=0.8,  # Higher for more varied responses
        max_tokens=1024,
        response_format="json",
    )

    if not result["success"]:
        return result

    return {
        "success": True,
        "persona_name": persona.get("name"),
        "platform": platform,
        "response": result["content"],
    }
