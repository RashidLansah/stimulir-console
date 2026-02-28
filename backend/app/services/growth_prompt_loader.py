"""
Growth Prompt Loader

Loads browser-use prompts from YAML files instead of hardcoded strings.
This allows easy customization of prompts without code changes.

Prompt files location: backend/app/prompts/growth/*.yaml

Each YAML file contains prompts for a specific platform with:
- name: Template for prompt name (supports {variables})
- description: Human-readable description
- platform: Target platform identifier
- estimated_duration_seconds: Expected execution time
- requires_auth: Whether the platform needs authentication
- prompt: The actual prompt template with {variables}
"""
import html
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Any, Optional
import yaml

logger = logging.getLogger(__name__)

# Base directory for prompt files
DEFAULT_PROMPTS_DIR = Path(__file__).parent.parent / "prompts" / "growth"


def get_prompts_dir() -> Path:
    """Get the prompts directory from config or use default."""
    try:
        from app.core.config import settings
        if settings.GROWTH_PROMPTS_DIR:
            return Path(settings.GROWTH_PROMPTS_DIR)
    except Exception:
        pass
    return DEFAULT_PROMPTS_DIR


PROMPTS_DIR = get_prompts_dir()


@dataclass
class GrowthResearchPrompt:
    """A growth research prompt with metadata."""
    name: str
    description: str
    prompt: str
    target_platform: str
    estimated_duration_seconds: int = 120
    requires_auth: bool = False


class GrowthPromptTemplateError(RuntimeError):
    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


def escape_xml(value: Any) -> str:
    """Escape special characters for safe XML embedding."""
    if value is None:
        return ""
    return html.escape(str(value))


class PromptLoader:
    """
    Loads and caches prompts from YAML files.

    Usage:
        loader = PromptLoader()
        prompt = loader.get_prompt('reddit', 'signal_search', subreddit='programming', keyword='automation')
    """

    def __init__(self, prompts_dir: Path = PROMPTS_DIR):
        self.prompts_dir = prompts_dir
        self._cache: Dict[str, Dict[str, Any]] = {}
        self._loaded = False

    def _load_all(self) -> None:
        """Load all YAML prompt files into cache."""
        if self._loaded:
            return

        if not self.prompts_dir.exists():
            logger.warning(f"Prompts directory not found: {self.prompts_dir}")
            self._loaded = True
            return

        for yaml_file in self.prompts_dir.glob("*.yaml"):
            platform = yaml_file.stem  # e.g., 'reddit' from 'reddit.yaml'
            try:
                with open(yaml_file, 'r', encoding='utf-8') as f:
                    data = yaml.safe_load(f)
                    if data:
                        self._cache[platform] = data
                        logger.info(f"Loaded {len(data)} prompts from {yaml_file.name}")
            except Exception as e:
                logger.error(f"Failed to load prompts from {yaml_file}: {e}")

        self._loaded = True

    def reload(self) -> None:
        """Force reload all prompts from disk."""
        self._cache.clear()
        self._loaded = False
        self._load_all()

    def get_platforms(self) -> List[str]:
        """Get list of available platforms."""
        self._load_all()
        return list(self._cache.keys())

    def get_prompt_types(self, platform: str) -> List[str]:
        """Get list of prompt types for a platform."""
        self._load_all()
        if platform not in self._cache:
            return []
        return [k for k in self._cache[platform].keys() if not k.startswith('_')]

    def get_prompt(
        self,
        platform: str,
        prompt_type: str,
        **variables
    ) -> GrowthResearchPrompt:
        """
        Get a prompt with variables substituted.

        Args:
            platform: Platform name (e.g., 'reddit', 'twitter')
            prompt_type: Type of prompt (e.g., 'signal_search', 'community_analysis')
            **variables: Variables to substitute in the prompt

        Returns:
            GrowthResearchPrompt with substituted values.
        """
        self._load_all()

        if platform not in self._cache:
            raise GrowthPromptTemplateError(
                "missing_platform",
                f"Platform '{platform}' not found in growth prompt templates.",
            )

        if prompt_type not in self._cache[platform]:
            raise GrowthPromptTemplateError(
                "missing_prompt_type",
                f"Prompt type '{prompt_type}' not found for platform '{platform}'.",
            )

        template = self._cache[platform][prompt_type]

        # Escape all variable values for safe XML embedding
        escaped_vars = {k: escape_xml(v) for k, v in variables.items()}

        try:
            # Substitute variables in all template fields
            name = template.get('name', f'{platform}_{prompt_type}').format(**escaped_vars)
            description = template.get('description', '').format(**escaped_vars)
            prompt = template.get('prompt', '').format(**escaped_vars)

            return GrowthResearchPrompt(
                name=name,
                description=description,
                prompt=prompt,
                target_platform=template.get('platform', platform),
                estimated_duration_seconds=template.get('estimated_duration_seconds', 120),
                requires_auth=template.get('requires_auth', False),
            )
        except KeyError as e:
            raise GrowthPromptTemplateError(
                "missing_variable",
                f"Missing variable {e} in prompt template {platform}/{prompt_type}.",
            ) from e
        except Exception as e:
            raise GrowthPromptTemplateError(
                "prompt_render_failed",
                f"Failed to build prompt {platform}/{prompt_type}: {e}",
            ) from e

    def get_raw_template(self, platform: str, prompt_type: str) -> Optional[Dict[str, Any]]:
        """Get the raw template without substitution (for inspection/editing)."""
        self._load_all()

        if platform not in self._cache:
            return None

        return self._cache[platform].get(prompt_type)


# Singleton instance
_loader_instance: Optional[PromptLoader] = None


def get_prompt_loader() -> PromptLoader:
    """Get the singleton PromptLoader instance."""
    global _loader_instance
    if _loader_instance is None:
        _loader_instance = PromptLoader()
    return _loader_instance


def generate_research_prompts_for_topic(topic_data: Dict[str, Any]) -> List[GrowthResearchPrompt]:
    """
    Generate all research prompts for a topic using YAML templates.

    Args:
        topic_data: Dictionary containing:
            - keywords: List of search keywords
            - subreddits: List of subreddits to search
            - hn_tags: List of HN tags/types
            - twitter_hashtags: List of Twitter hashtags
            - linkedin_keywords: List of LinkedIn keywords

    Returns:
        List of GrowthResearchPrompt objects to execute
    """
    loader = get_prompt_loader()
    prompts = []

    keywords = topic_data.get("keywords", [])
    subreddits = topic_data.get("subreddits", [])
    twitter_hashtags = topic_data.get("twitter_hashtags", [])
    linkedin_keywords = topic_data.get("linkedin_keywords", [])

    # Reddit searches
    for subreddit in subreddits:
        for keyword in keywords:
            prompt = loader.get_prompt('reddit', 'signal_search',
                                       subreddit=subreddit, keyword=keyword)
            if prompt:
                prompts.append(prompt)

        # Also analyze the community itself
        prompt = loader.get_prompt('reddit', 'community_analysis', subreddit=subreddit)
        if prompt:
            prompts.append(prompt)

    # Hacker News searches
    for keyword in keywords:
        prompt = loader.get_prompt('hackernews', 'signal_search', keyword=keyword)
        if prompt:
            prompts.append(prompt)

        # Also check Ask HN
        prompt = loader.get_prompt('hackernews', 'ask_hn_search', keyword=keyword)
        if prompt:
            prompts.append(prompt)

    # Twitter searches
    hashtags_str = " ".join(twitter_hashtags) if twitter_hashtags else ""
    for keyword in keywords:
        prompt = loader.get_prompt('twitter', 'signal_search',
                                   keyword=keyword, hashtags=hashtags_str)
        if prompt:
            prompts.append(prompt)

    # Twitter hashtag monitoring
    for hashtag in twitter_hashtags:
        clean_hashtag = hashtag.lstrip("#")
        prompt = loader.get_prompt('twitter', 'hashtag_search', hashtag=clean_hashtag)
        if prompt:
            prompts.append(prompt)

    # LinkedIn searches require explicit linkedin_keywords (no fallback from generic keywords).
    if not linkedin_keywords:
        raise GrowthPromptTemplateError(
            "missing_linkedin_keywords",
            "Missing required linkedin_keywords for LinkedIn growth prompt generation.",
        )
    for keyword in linkedin_keywords:
        prompt = loader.get_prompt('linkedin', 'signal_search', keyword=keyword)
        if prompt:
            prompts.append(prompt)

    # Instagram hashtag monitoring
    for hashtag in twitter_hashtags:
        clean_hashtag = hashtag.lstrip("#")
        prompt = loader.get_prompt('instagram', 'hashtag_search', hashtag=clean_hashtag)
        if prompt:
            prompts.append(prompt)

    # Product Hunt for competitive intel (limit to first 2 keywords)
    for keyword in keywords[:2]:
        prompt = loader.get_prompt('producthunt', 'signal_search',
                                   keyword=keyword, category='fintech')
        if prompt:
            prompts.append(prompt)

    logger.info(f"Generated {len(prompts)} research prompts for topic")
    return prompts


# Backwards compatibility - expose individual prompt getters
def get_reddit_search_prompt(subreddit: str, keyword: str) -> Optional[GrowthResearchPrompt]:
    """Generate a Reddit search prompt."""
    return get_prompt_loader().get_prompt('reddit', 'signal_search',
                                          subreddit=subreddit, keyword=keyword)


def get_reddit_community_prompt(subreddit: str) -> Optional[GrowthResearchPrompt]:
    """Generate a Reddit community analysis prompt."""
    return get_prompt_loader().get_prompt('reddit', 'community_analysis', subreddit=subreddit)


def get_hackernews_search_prompt(keyword: str) -> Optional[GrowthResearchPrompt]:
    """Generate a Hacker News search prompt."""
    return get_prompt_loader().get_prompt('hackernews', 'signal_search', keyword=keyword)


def get_twitter_search_prompt(keyword: str, hashtags: List[str] = None) -> Optional[GrowthResearchPrompt]:
    """Generate a Twitter/X search prompt."""
    hashtags_str = " ".join(hashtags) if hashtags else ""
    return get_prompt_loader().get_prompt('twitter', 'signal_search',
                                          keyword=keyword, hashtags=hashtags_str)


def get_linkedin_search_prompt(keyword: str) -> Optional[GrowthResearchPrompt]:
    """Generate a LinkedIn search prompt."""
    return get_prompt_loader().get_prompt('linkedin', 'signal_search', keyword=keyword)


def get_instagram_search_prompt(hashtag: str) -> Optional[GrowthResearchPrompt]:
    """Generate an Instagram search prompt."""
    return get_prompt_loader().get_prompt('instagram', 'hashtag_search', hashtag=hashtag)


def get_producthunt_search_prompt(keyword: str, category: str = "fintech") -> Optional[GrowthResearchPrompt]:
    """Generate a Product Hunt search prompt."""
    return get_prompt_loader().get_prompt('producthunt', 'signal_search',
                                          keyword=keyword, category=category)
