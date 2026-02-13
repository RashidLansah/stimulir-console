"""
Growth Research Prompts - Browser-use templates for demand radar.

XML-tagged templates for safe browser automation to capture demand signals
from Reddit, Hacker News, Twitter/X, LinkedIn, Instagram, and other platforms.

Uses the same security patterns as research_prompts.py:
- NEVER concatenate user data directly into prompts
- Use XML tags to clearly delimit data sections
- Escape special characters in user input
"""
import html
from typing import List, Dict, Any
from dataclasses import dataclass


@dataclass
class GrowthResearchPrompt:
    """A growth research prompt with metadata."""
    name: str
    description: str
    prompt: str
    target_platform: str
    estimated_duration_seconds: int = 120


def escape_xml(value: Any) -> str:
    """Escape special characters for safe XML embedding."""
    if value is None:
        return ""
    return html.escape(str(value))


# =============================================================================
# REDDIT RESEARCH PROMPTS
# =============================================================================

REDDIT_SIGNAL_SEARCH = """
You are researching Reddit to find demand signals for browser automation and finance tools.

<search_parameters>
  <subreddit>{subreddit}</subreddit>
  <keyword>{keyword}</keyword>
  <sort>new</sort>
  <time_filter>week</time_filter>
</search_parameters>

<instructions>
1. Navigate to https://old.reddit.com/r/{subreddit}/search?q={keyword}&restrict_sr=1&sort=new&t=week

2. Wait for the page to load completely.

3. For each relevant post in the search results (up to 10 posts):
   a. Note the post title, author username, upvote count, and comment count
   b. Look for indicators of pain or frustration:
      - Complaints about manual processes
      - Questions about automation tools
      - Frustration with existing solutions
      - Budget or timeline mentions
   c. Look for buying triggers:
      - "looking for recommendations"
      - "need help with"
      - "what tools do you use"
      - "budget for"
      - "deadline"

4. For the top 3 most relevant posts, click into them to read comments:
   a. Look for additional context in comments
   b. Note any tool recommendations mentioned
   c. Identify the specific pain points discussed

5. STOP after collecting signals from 10 posts.

IMPORTANT:
- Do NOT interact with posts (no voting, commenting, or following)
- Only observe and extract information
- Focus on posts from the last 7 days
</instructions>

<output_format>
Return a JSON array of signals:
[
  {{
    "source": "reddit",
    "source_url": "https://reddit.com/r/{subreddit}/comments/...",
    "source_id": "post_id",
    "title": "Post title",
    "content": "Brief summary of post content",
    "author": "username",
    "author_profile_url": "https://reddit.com/user/username",
    "pain_points": ["pain point 1", "pain point 2"],
    "buying_triggers": ["trigger 1", "trigger 2"],
    "sentiment": -0.5,  // -1 to 1 scale
    "urgency_score": 0.7,  // 0 to 1 scale
    "upvotes": 45,
    "comments": 12,
    "captured_at": "2024-01-15T10:30:00Z"
  }}
]
</output_format>
"""


REDDIT_COMMUNITY_ANALYSIS = """
You are analyzing a subreddit to understand the community and find engagement opportunities.

<target_subreddit>{subreddit}</target_subreddit>

<instructions>
1. Navigate to https://old.reddit.com/r/{subreddit}

2. Analyze the subreddit:
   a. Read the sidebar/about section for rules and culture
   b. Note the subscriber count and active users
   c. Identify the top post types (questions, discussions, announcements)
   d. Note posting frequency and engagement levels

3. Look at the top posts from this week:
   a. What topics get the most engagement?
   b. What language/tone is used?
   c. Are promotional posts allowed or frowned upon?

4. Identify recurring themes and pain points:
   a. What problems do people frequently discuss?
   b. What tools/solutions are commonly mentioned?
   c. What frustrations come up repeatedly?

5. Assess opportunity for engagement:
   a. Is this community receptive to tool recommendations?
   b. What value could we provide?
   c. What's the best way to engage authentically?
</instructions>

<output_format>
Return a JSON object:
{{
  "subreddit": "r/{subreddit}",
  "subscribers": 150000,
  "active_users": 500,
  "culture": {{
    "tone": "professional/casual/technical",
    "self_promotion_rules": "description of rules",
    "engagement_style": "description"
  }},
  "top_themes": [
    {{"theme": "theme 1", "frequency": "high/medium/low"}},
    {{"theme": "theme 2", "frequency": "high/medium/low"}}
  ],
  "common_pain_points": ["pain 1", "pain 2"],
  "tools_mentioned": ["tool 1", "tool 2"],
  "engagement_opportunity": {{
    "score": 0.7,  // 0-1
    "recommended_approach": "description",
    "topics_to_engage": ["topic 1", "topic 2"]
  }}
}}
</output_format>
"""


# =============================================================================
# HACKER NEWS RESEARCH PROMPTS
# =============================================================================

HACKERNEWS_SIGNAL_SEARCH = """
You are researching Hacker News to find demand signals from the tech/startup community.

<search_parameters>
  <keyword>{keyword}</keyword>
  <search_type>story</search_type>
  <time_range>week</time_range>
</search_parameters>

<instructions>
1. Navigate to https://hn.algolia.com/?q={keyword}&type=story&dateRange=pastWeek&sort=byDate

2. Wait for search results to load.

3. For each relevant story (up to 10):
   a. Note the title, author, points, and comment count
   b. Identify if it's:
      - Ask HN (question/advice seeking)
      - Show HN (product launch)
      - Regular story/article
   c. Look for pain points and buying triggers

4. For the top 3 most relevant stories, click to read comments:
   a. Look at the discussion quality
   b. Note any specific tools or solutions mentioned
   c. Identify frustrations and needs expressed

5. Also check "Ask HN" posts specifically:
   Navigate to https://hn.algolia.com/?q={keyword}&type=ask_hn&dateRange=pastMonth
   These often contain explicit requests for tool recommendations.
</instructions>

<output_format>
Return a JSON array of signals:
[
  {{
    "source": "hackernews",
    "source_url": "https://news.ycombinator.com/item?id=...",
    "source_id": "item_id",
    "title": "Story title",
    "content": "Brief summary",
    "author": "username",
    "story_type": "ask_hn/show_hn/story",
    "pain_points": ["pain 1", "pain 2"],
    "buying_triggers": ["trigger 1"],
    "sentiment": 0.2,
    "urgency_score": 0.5,
    "points": 150,
    "comments": 45,
    "captured_at": "2024-01-15T10:30:00Z"
  }}
]
</output_format>
"""


# =============================================================================
# TWITTER/X RESEARCH PROMPTS
# =============================================================================

TWITTER_SIGNAL_SEARCH = """
You are researching Twitter/X to find demand signals and conversations.

<search_parameters>
  <keyword>{keyword}</keyword>
  <hashtags>{hashtags}</hashtags>
  <time_filter>recent</time_filter>
</search_parameters>

<instructions>
1. Navigate to https://twitter.com/search?q={keyword}&f=live

2. Scroll through recent tweets (last 7 days).

3. For each relevant tweet (up to 15):
   a. Note the tweet content, author handle, likes, retweets, replies
   b. Look for:
      - Questions asking for recommendations
      - Complaints about tools or processes
      - Discussions about pain points
      - Mentions of budget or timelines
   c. Assess if the author is a potential buyer:
      - Check their bio
      - Look at follower count
      - Note their industry/role if visible

4. Also search with hashtags if provided:
   Navigate to https://twitter.com/search?q=%23{hashtag}&f=live

5. Focus on tweets from accounts that look like:
   - Finance/accounting professionals
   - Startup founders
   - Operations/RevOps roles
   - Small business owners
</instructions>

<output_format>
Return a JSON array of signals:
[
  {{
    "source": "twitter_x",
    "source_url": "https://twitter.com/user/status/...",
    "source_id": "tweet_id",
    "title": null,
    "content": "Tweet text",
    "author": "@handle",
    "author_profile_url": "https://twitter.com/handle",
    "author_bio": "Bio text",
    "author_followers": 5000,
    "pain_points": ["pain 1"],
    "buying_triggers": ["trigger 1"],
    "sentiment": -0.3,
    "urgency_score": 0.6,
    "likes": 25,
    "retweets": 5,
    "replies": 8,
    "captured_at": "2024-01-15T10:30:00Z"
  }}
]
</output_format>
"""


# =============================================================================
# LINKEDIN RESEARCH PROMPTS
# =============================================================================

LINKEDIN_SIGNAL_SEARCH = """
You are researching LinkedIn to find demand signals from professionals.

<search_parameters>
  <keyword>{keyword}</keyword>
  <content_type>posts</content_type>
</search_parameters>

<instructions>
1. Navigate to https://www.linkedin.com/search/results/content/?keywords={keyword}&sortBy=%22date_posted%22

2. If prompted to log in, this task requires authentication. Note this and stop.

3. For each relevant post (up to 10):
   a. Note the post content, author name, title, company
   b. Look for:
      - Questions about tools or processes
      - Complaints or frustrations shared
      - Discussions about challenges
      - Requests for recommendations
   c. Note engagement (likes, comments)

4. For the most promising posts, check the author's profile:
   a. What's their role/title?
   b. What company are they at?
   c. Are they a decision maker?

5. Focus on posts from:
   - CFOs, Controllers, VP Finance
   - Founders and CEOs
   - Operations leaders
   - Finance professionals
</instructions>

<output_format>
Return a JSON array of signals:
[
  {{
    "source": "linkedin",
    "source_url": "https://linkedin.com/posts/...",
    "source_id": "post_id",
    "title": null,
    "content": "Post content summary",
    "author": "Full Name",
    "author_profile_url": "https://linkedin.com/in/...",
    "author_title": "CFO at Company",
    "author_company": "Company Name",
    "pain_points": ["pain 1"],
    "buying_triggers": ["trigger 1"],
    "sentiment": 0.0,
    "urgency_score": 0.4,
    "likes": 150,
    "comments": 30,
    "captured_at": "2024-01-15T10:30:00Z"
  }}
]

If login is required, return:
{{
  "error": "authentication_required",
  "message": "LinkedIn login required to access content"
}}
</output_format>
"""


# =============================================================================
# INSTAGRAM RESEARCH PROMPTS
# =============================================================================

INSTAGRAM_SIGNAL_SEARCH = """
You are researching Instagram to find demand signals, particularly from small business owners.

<search_parameters>
  <hashtag>{hashtag}</hashtag>
</search_parameters>

<instructions>
1. Navigate to https://www.instagram.com/explore/tags/{hashtag}/

2. If prompted to log in, note this and stop.

3. For recent posts with the hashtag (up to 10):
   a. Note the post caption, author handle
   b. Look for:
      - Small business owners sharing challenges
      - Finance/accounting related questions
      - Tool recommendations being asked
   c. Note engagement (likes, comments)

4. Focus on:
   - Business accounts
   - Posts discussing operations challenges
   - Reels about business tips (often reveal pain points)

5. Check if any posts mention:
   - Manual processes
   - Time-consuming tasks
   - Tool frustrations
   - Looking for solutions
</instructions>

<output_format>
Return a JSON array of signals:
[
  {{
    "source": "instagram",
    "source_url": "https://instagram.com/p/...",
    "source_id": "post_id",
    "title": null,
    "content": "Caption text",
    "author": "@handle",
    "author_profile_url": "https://instagram.com/handle",
    "pain_points": ["pain 1"],
    "buying_triggers": [],
    "sentiment": 0.1,
    "urgency_score": 0.3,
    "likes": 500,
    "comments": 25,
    "captured_at": "2024-01-15T10:30:00Z"
  }}
]

If login is required, return:
{{
  "error": "authentication_required",
  "message": "Instagram login required to access content"
}}
</output_format>
"""


# =============================================================================
# MAP OF REDDIT ANALYSIS
# =============================================================================

MAP_OF_REDDIT_ANALYSIS = """
You are analyzing subreddit relationships using the Map of Reddit visualization.

<target_subreddit>{subreddit}</target_subreddit>

<instructions>
1. Navigate to https://anvaka.github.io/map-of-reddit/

2. Wait for the map to fully load (may take a moment).

3. Use the search box to find "{subreddit}":
   a. Type the subreddit name in the search
   b. Click on the result to center the map

4. Analyze the visual cluster:
   a. What cluster/region does this subreddit belong to?
   b. What are the nearest adjacent subreddits (within the cluster)?
   c. What are the connections to other clusters?

5. Note the community relationships:
   a. List 10-15 closest subreddits by proximity
   b. Identify any surprising connections
   c. Note the overall theme of the cluster

6. For each adjacent subreddit, assess:
   a. Is it relevant to our ICP?
   b. What's the potential audience overlap?
   c. Should we monitor this community too?
</instructions>

<output_format>
Return a JSON object:
{{
  "target_subreddit": "r/{subreddit}",
  "cluster_name": "Finance & Business",
  "cluster_theme": "Description of the cluster theme",
  "adjacent_communities": [
    {{
      "subreddit": "r/adjacent1",
      "proximity_rank": 1,
      "relevance_score": 0.9,
      "theme": "Description",
      "should_monitor": true
    }},
    {{
      "subreddit": "r/adjacent2",
      "proximity_rank": 2,
      "relevance_score": 0.7,
      "theme": "Description",
      "should_monitor": true
    }}
  ],
  "cross_cluster_connections": [
    {{
      "cluster": "Tech/Startups",
      "connection_subreddit": "r/startups",
      "relevance": "high"
    }}
  ],
  "recommended_expansion": [
    "r/subreddit1",
    "r/subreddit2"
  ]
}}
</output_format>
"""


# =============================================================================
# PRODUCTHUNT RESEARCH PROMPTS  
# =============================================================================

PRODUCTHUNT_SIGNAL_SEARCH = """
You are researching Product Hunt to find demand signals and competitive intelligence.

<search_parameters>
  <keyword>{keyword}</keyword>
  <category>{category}</category>
</search_parameters>

<instructions>
1. Navigate to https://www.producthunt.com/search?q={keyword}

2. Review search results for relevant products:
   a. Note product names and descriptions
   b. Look at upvote counts and comment counts
   c. Identify direct and indirect competitors

3. For top 5 most relevant products, click to view:
   a. Read the product description
   b. Check the comments for:
      - Feature requests (unmet needs)
      - Complaints (pain points)
      - Questions about capabilities
   c. Note the maker's responses

4. Also check recent launches in the category:
   Navigate to https://www.producthunt.com/topics/{category}
   Look for:
   - New competitors
   - Market trends
   - User reactions

5. Focus on comments that reveal:
   - What users wish the product could do
   - Problems users are trying to solve
   - Comparisons to other tools
</instructions>

<output_format>
Return a JSON object:
{{
  "search_query": "{keyword}",
  "competitors_found": [
    {{
      "name": "Product Name",
      "url": "https://producthunt.com/posts/...",
      "tagline": "Product tagline",
      "upvotes": 500,
      "comments": 50,
      "launch_date": "2024-01-10"
    }}
  ],
  "market_signals": [
    {{
      "signal_type": "feature_request",
      "content": "User comment requesting feature",
      "source_product": "Product Name",
      "source_url": "comment URL"
    }}
  ],
  "pain_points_mentioned": ["pain 1", "pain 2"],
  "trends_identified": ["trend 1", "trend 2"]
}}
</output_format>
"""


# =============================================================================
# PROMPT GENERATION FUNCTIONS
# =============================================================================

def get_reddit_search_prompt(subreddit: str, keyword: str) -> GrowthResearchPrompt:
    """Generate a Reddit search prompt."""
    return GrowthResearchPrompt(
        name=f"reddit_search_{subreddit}_{keyword}",
        description=f"Search r/{subreddit} for '{keyword}' signals",
        prompt=REDDIT_SIGNAL_SEARCH.format(
            subreddit=escape_xml(subreddit),
            keyword=escape_xml(keyword),
        ),
        target_platform="reddit",
        estimated_duration_seconds=180,
    )


def get_reddit_community_prompt(subreddit: str) -> GrowthResearchPrompt:
    """Generate a Reddit community analysis prompt."""
    return GrowthResearchPrompt(
        name=f"reddit_community_{subreddit}",
        description=f"Analyze r/{subreddit} community",
        prompt=REDDIT_COMMUNITY_ANALYSIS.format(
            subreddit=escape_xml(subreddit),
        ),
        target_platform="reddit",
        estimated_duration_seconds=240,
    )


def get_hackernews_search_prompt(keyword: str) -> GrowthResearchPrompt:
    """Generate a Hacker News search prompt."""
    return GrowthResearchPrompt(
        name=f"hn_search_{keyword}",
        description=f"Search HN for '{keyword}' signals",
        prompt=HACKERNEWS_SIGNAL_SEARCH.format(
            keyword=escape_xml(keyword),
        ),
        target_platform="hackernews",
        estimated_duration_seconds=180,
    )


def get_twitter_search_prompt(keyword: str, hashtags: List[str] = None) -> GrowthResearchPrompt:
    """Generate a Twitter/X search prompt."""
    hashtags_str = " ".join(hashtags) if hashtags else ""
    return GrowthResearchPrompt(
        name=f"twitter_search_{keyword}",
        description=f"Search Twitter for '{keyword}' signals",
        prompt=TWITTER_SIGNAL_SEARCH.format(
            keyword=escape_xml(keyword),
            hashtags=escape_xml(hashtags_str),
        ),
        target_platform="twitter_x",
        estimated_duration_seconds=180,
    )


def get_linkedin_search_prompt(keyword: str) -> GrowthResearchPrompt:
    """Generate a LinkedIn search prompt."""
    return GrowthResearchPrompt(
        name=f"linkedin_search_{keyword}",
        description=f"Search LinkedIn for '{keyword}' signals",
        prompt=LINKEDIN_SIGNAL_SEARCH.format(
            keyword=escape_xml(keyword),
        ),
        target_platform="linkedin",
        estimated_duration_seconds=180,
    )


def get_instagram_search_prompt(hashtag: str) -> GrowthResearchPrompt:
    """Generate an Instagram search prompt."""
    return GrowthResearchPrompt(
        name=f"instagram_search_{hashtag}",
        description=f"Search Instagram for #{hashtag} signals",
        prompt=INSTAGRAM_SIGNAL_SEARCH.format(
            hashtag=escape_xml(hashtag),
        ),
        target_platform="instagram",
        estimated_duration_seconds=180,
    )


def get_map_of_reddit_prompt(subreddit: str) -> GrowthResearchPrompt:
    """Generate a Map of Reddit analysis prompt."""
    return GrowthResearchPrompt(
        name=f"map_of_reddit_{subreddit}",
        description=f"Analyze r/{subreddit} community relationships",
        prompt=MAP_OF_REDDIT_ANALYSIS.format(
            subreddit=escape_xml(subreddit),
        ),
        target_platform="map_of_reddit",
        estimated_duration_seconds=300,
    )


def get_producthunt_search_prompt(keyword: str, category: str = "fintech") -> GrowthResearchPrompt:
    """Generate a Product Hunt search prompt."""
    return GrowthResearchPrompt(
        name=f"producthunt_search_{keyword}",
        description=f"Search Product Hunt for '{keyword}'",
        prompt=PRODUCTHUNT_SIGNAL_SEARCH.format(
            keyword=escape_xml(keyword),
            category=escape_xml(category),
        ),
        target_platform="producthunt",
        estimated_duration_seconds=240,
    )


def generate_research_prompts_for_topic(topic_data: Dict[str, Any]) -> List[GrowthResearchPrompt]:
    """
    Generate all research prompts for a topic.
    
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
    prompts = []
    
    keywords = topic_data.get("keywords", [])
    subreddits = topic_data.get("subreddits", [])
    twitter_hashtags = topic_data.get("twitter_hashtags", [])
    linkedin_keywords = topic_data.get("linkedin_keywords", [])
    
    # Reddit searches
    for subreddit in subreddits:
        for keyword in keywords:
            prompts.append(get_reddit_search_prompt(subreddit, keyword))
        # Also analyze the community itself
        prompts.append(get_reddit_community_prompt(subreddit))
        # And map relationships
        prompts.append(get_map_of_reddit_prompt(subreddit))
    
    # Hacker News searches
    for keyword in keywords:
        prompts.append(get_hackernews_search_prompt(keyword))
    
    # Twitter searches
    for keyword in keywords:
        prompts.append(get_twitter_search_prompt(keyword, twitter_hashtags))
    
    # LinkedIn searches
    for keyword in linkedin_keywords or keywords:
        prompts.append(get_linkedin_search_prompt(keyword))
    
    # Instagram searches (using hashtag versions of keywords)
    for hashtag in twitter_hashtags:
        clean_hashtag = hashtag.lstrip("#")
        prompts.append(get_instagram_search_prompt(clean_hashtag))
    
    # Product Hunt for competitive intel
    for keyword in keywords[:2]:  # Limit to avoid too many
        prompts.append(get_producthunt_search_prompt(keyword))
    
    return prompts
