"""
Growth Enrichment Prompts - Browser-use templates for lead enrichment.

XML-tagged templates for browser automation to enrich leads with data from:
- LinkedIn (profiles and company pages)
- Crunchbase (funding, company info)
- G2/Capterra (tech stack, reviews)
- Twitter/X (activity, interests)
- GitHub (for technical leads)
- Company websites (team, pricing, jobs)

Uses the same security patterns as research_prompts.py.
"""
import html
from typing import Any
from dataclasses import dataclass


@dataclass
class EnrichmentPrompt:
    """An enrichment prompt with metadata."""
    name: str
    description: str
    prompt: str
    source: str
    priority: int = 0  # Higher = run first
    requires_auth: bool = False


def escape_xml(value: Any) -> str:
    """Escape special characters for safe XML embedding."""
    if value is None:
        return ""
    return html.escape(str(value))


# =============================================================================
# LINKEDIN ENRICHMENT
# =============================================================================

LINKEDIN_PERSON_ENRICHMENT = """
You are researching a lead on LinkedIn to gather professional context.

<lead>
  <name>{name}</name>
  <company>{company}</company>
  <email_domain>{email_domain}</email_domain>
  <linkedin_url>{linkedin_url}</linkedin_url>
</lead>

<instructions>
1. If a LinkedIn URL is provided, navigate directly to it:
   {linkedin_url}
   
   If no URL, search for the person:
   Navigate to https://www.linkedin.com/search/results/people/?keywords={name}%20{company}

2. If login is required, note this and return an authentication error.

3. From the profile page, extract:
   a. Full name and headline
   b. Current job title and company
   c. Time in current role
   d. Location
   e. About/summary section (if visible)
   f. Experience section - last 3 roles:
      - Title
      - Company
      - Duration
   g. Education (top entry)
   h. Connection count (as a seniority indicator)
   i. Any recent posts or activity (last 3)

4. If the person works at a company, also check the company page:
   a. Company size (employee count)
   b. Industry
   c. Headquarters location
   d. Founded year
   e. Company description

5. Look for signals:
   a. Are they hiring? (job posts)
   b. Recent announcements
   c. Growth indicators
</instructions>

<output_format>
Return a JSON object:
{{
  "source": "linkedin",
  "profile_found": true/false,
  "linkedin_url": "https://linkedin.com/in/...",
  "person": {{
    "name": "Full Name",
    "headline": "Headline text",
    "title": "Current Title",
    "company": "Company Name",
    "time_in_role": "2 years",
    "location": "San Francisco, CA",
    "about": "Summary text...",
    "connections": "500+",
    "experience": [
      {{
        "title": "Title",
        "company": "Company",
        "duration": "2022 - Present",
        "description": "..."
      }}
    ],
    "education": {{
      "school": "University",
      "degree": "MBA",
      "year": "2015"
    }}
  }},
  "company": {{
    "name": "Company Name",
    "linkedin_url": "https://linkedin.com/company/...",
    "employees": "201-500",
    "industry": "Financial Services",
    "location": "San Francisco, CA",
    "founded": "2018",
    "description": "Company description..."
  }},
  "signals": {{
    "is_hiring": true,
    "recent_news": ["Raised Series B", "..."],
    "growth_indicators": ["Hiring 10+ finance roles"]
  }},
  "recent_activity": [
    {{
      "type": "post",
      "content": "Post summary...",
      "date": "2024-01-10"
    }}
  ]
}}

If login is required, return:
{{
  "source": "linkedin",
  "error": "authentication_required",
  "message": "LinkedIn login required to access profile"
}}
</output_format>
"""


# =============================================================================
# CRUNCHBASE ENRICHMENT
# =============================================================================

CRUNCHBASE_COMPANY_ENRICHMENT = """
You are researching a company on Crunchbase to gather funding and growth data.

<company>
  <name>{company_name}</name>
  <domain>{domain}</domain>
</company>

<instructions>
1. Navigate to https://www.crunchbase.com/textsearch?q={company_name}

2. Find the most likely matching company (match by name and/or domain).

3. Click into the company profile and extract:
   a. Company overview:
      - Description
      - Founded date
      - Headquarters
      - Employee count range
      - Website
   
   b. Funding information:
      - Total funding raised
      - Last funding round (type, amount, date)
      - All funding rounds (type, amount, date)
      - Notable investors
   
   c. People:
      - Founders
      - Key executives
   
   d. Categories and tags
   
   e. Acquisitions (if any)
   
   f. Recent news mentions

4. If company requires login to view full details, note what's visible publicly.
</instructions>

<output_format>
Return a JSON object:
{{
  "source": "crunchbase",
  "company_found": true/false,
  "crunchbase_url": "https://crunchbase.com/organization/...",
  "company": {{
    "name": "Company Name",
    "description": "Description...",
    "founded": "2018",
    "headquarters": "San Francisco, CA",
    "employees": "51-100",
    "website": "https://company.com",
    "categories": ["Fintech", "B2B", "SaaS"]
  }},
  "funding": {{
    "total_raised": "$15M",
    "last_round": {{
      "type": "Series A",
      "amount": "$10M",
      "date": "2023-06",
      "investors": ["Investor 1", "Investor 2"]
    }},
    "all_rounds": [
      {{
        "type": "Seed",
        "amount": "$2M",
        "date": "2021-03"
      }},
      {{
        "type": "Series A",
        "amount": "$10M",
        "date": "2023-06"
      }}
    ]
  }},
  "people": {{
    "founders": ["Founder 1", "Founder 2"],
    "executives": [
      {{"name": "Name", "title": "CEO"}}
    ]
  }},
  "acquisitions": [],
  "recent_news": ["News item 1", "News item 2"]
}}
</output_format>
"""


# =============================================================================
# G2 / CAPTERRA ENRICHMENT
# =============================================================================

G2_TECH_STACK_ENRICHMENT = """
You are researching a company's tech stack and software usage on G2.

<company>
  <name>{company_name}</name>
  <domain>{domain}</domain>
</company>

<instructions>
1. Navigate to https://www.g2.com/search?utf8=%E2%9C%93&query={company_name}

2. Look for the company in two ways:
   a. As a VENDOR (if they sell software)
   b. As a BUYER (reviews they've written about tools they use)

3. If the company is a vendor:
   a. Note their product categories
   b. Check competitors listed
   c. Look at recent reviews for pain points

4. Search for reviews written by employees of this company:
   a. Navigate to reviews and filter by company
   b. Identify what tools they use
   c. Note what they like/dislike about their tools

5. Also check: https://www.capterra.com/search/?query={company_name}
   For additional software stack intel.

6. Compile a list of:
   a. Software tools they use (mentioned in reviews)
   b. Competitors (if they're a vendor)
   c. Unmet needs (from negative reviews or requests)
</instructions>

<output_format>
Return a JSON object:
{{
  "source": "g2",
  "company_found": true/false,
  "is_vendor": true/false,
  "as_vendor": {{
    "product_name": "Their Product",
    "g2_url": "https://g2.com/products/...",
    "category": "Accounting Software",
    "rating": 4.5,
    "review_count": 150,
    "competitors": [
      {{"name": "Competitor 1", "comparison_url": "..."}}
    ],
    "top_complaints": ["complaint 1", "complaint 2"]
  }},
  "tech_stack": [
    {{
      "tool": "Salesforce",
      "category": "CRM",
      "source": "G2 review",
      "sentiment": "positive"
    }},
    {{
      "tool": "QuickBooks",
      "category": "Accounting",
      "source": "G2 review",
      "sentiment": "neutral"
    }}
  ],
  "unmet_needs": [
    "Better reporting capabilities",
    "Integration with X tool"
  ]
}}
</output_format>
"""


# =============================================================================
# TWITTER/X ENRICHMENT
# =============================================================================

TWITTER_PROFILE_ENRICHMENT = """
You are researching a person or company on Twitter/X to understand their activity and interests.

<target>
  <name>{name}</name>
  <company>{company}</company>
  <handle_hint>{twitter_handle}</handle_hint>
</target>

<instructions>
1. If a Twitter handle is provided, navigate directly:
   https://twitter.com/{twitter_handle}
   
   Otherwise, search for the person:
   https://twitter.com/search?q={name}%20{company}&f=user

2. Find the most likely matching profile.

3. From the profile, extract:
   a. Bio/description
   b. Location
   c. Website link
   d. Follower count
   e. Following count
   f. Join date
   g. Verified status

4. Look at their recent tweets (last 20):
   a. Topics they discuss
   b. Tone and style
   c. Engagement levels
   d. Any complaints or frustrations shared
   e. Tools or products mentioned

5. Check who they follow and interact with:
   a. Industry influencers
   b. Competitors
   c. Relevant companies

6. Identify engagement opportunities:
   a. Topics they care about
   b. Best time to engage (when are they active)
   c. How they prefer to communicate
</instructions>

<output_format>
Return a JSON object:
{{
  "source": "twitter",
  "profile_found": true/false,
  "twitter_url": "https://twitter.com/handle",
  "profile": {{
    "handle": "@handle",
    "name": "Display Name",
    "bio": "Bio text...",
    "location": "San Francisco",
    "website": "https://...",
    "followers": 5000,
    "following": 500,
    "joined": "2015",
    "verified": true
  }},
  "activity_analysis": {{
    "tweet_frequency": "daily/weekly/monthly",
    "primary_topics": ["fintech", "startups", "product"],
    "tone": "professional/casual/technical",
    "engagement_rate": "high/medium/low"
  }},
  "recent_tweets": [
    {{
      "content": "Tweet text...",
      "date": "2024-01-14",
      "likes": 50,
      "retweets": 10,
      "topic": "fintech"
    }}
  ],
  "pain_points_mentioned": ["manual processes", "tool X is frustrating"],
  "tools_mentioned": ["Tool 1", "Tool 2"],
  "engagement_opportunities": {{
    "recommended_topics": ["topic 1", "topic 2"],
    "best_approach": "Reply to tweets about X",
    "content_style": "technical/casual"
  }}
}}
</output_format>
"""


# =============================================================================
# GITHUB ENRICHMENT
# =============================================================================

GITHUB_PROFILE_ENRICHMENT = """
You are researching a technical lead on GitHub to understand their tech context.

<person>
  <name>{name}</name>
  <company>{company}</company>
  <email_handle>{email_handle}</email_handle>
</person>

<instructions>
1. Search for the person on GitHub:
   Navigate to https://github.com/search?q={name}+{company}&type=users
   
   Or try the email handle:
   https://github.com/search?q={email_handle}&type=users

2. Find the most likely matching profile.

3. From the profile, extract:
   a. Username and display name
   b. Bio
   c. Location
   d. Company (if listed)
   e. Website/blog
   f. Followers and following
   g. Public repositories count
   h. Contribution activity (green squares)

4. Look at their repositories:
   a. Top repositories by stars
   b. Languages used (frequency)
   c. Topics/tags
   d. Recent activity

5. Check their organizations:
   a. Companies they're associated with
   b. Open source projects

6. Also check if the company has a GitHub org:
   https://github.com/{company}
   Look for:
   - Tech stack indicators
   - Open source involvement
   - Engineering culture
</instructions>

<output_format>
Return a JSON object:
{{
  "source": "github",
  "profile_found": true/false,
  "github_url": "https://github.com/username",
  "profile": {{
    "username": "username",
    "name": "Display Name",
    "bio": "Bio text...",
    "location": "San Francisco",
    "company": "@company",
    "website": "https://...",
    "followers": 500,
    "following": 100,
    "public_repos": 45
  }},
  "tech_profile": {{
    "primary_languages": ["Python", "TypeScript", "Go"],
    "language_breakdown": {{
      "Python": 45,
      "TypeScript": 30,
      "Go": 15
    }},
    "frameworks": ["FastAPI", "React", "Docker"],
    "contribution_level": "high/medium/low"
  }},
  "top_repos": [
    {{
      "name": "repo-name",
      "description": "Description",
      "stars": 150,
      "language": "Python",
      "topics": ["api", "automation"]
    }}
  ],
  "organizations": ["org1", "org2"],
  "company_github": {{
    "org_url": "https://github.com/company",
    "public_repos": 25,
    "top_languages": ["Python", "JavaScript"],
    "engineering_signals": ["Active OSS", "Hiring devs"]
  }}
}}
</output_format>
"""


# =============================================================================
# COMPANY WEBSITE ENRICHMENT
# =============================================================================

COMPANY_WEBSITE_ENRICHMENT = """
You are researching a company's website to gather positioning and team information.

<company>
  <domain>{domain}</domain>
  <name>{company_name}</name>
</company>

<instructions>
1. Navigate to https://{domain}

2. Explore the main pages and extract:

   A. HOMEPAGE:
      - Main value proposition/headline
      - Key features highlighted
      - Target audience indicators
      - Pricing model hints (freemium, enterprise, etc.)

   B. ABOUT PAGE (usually /about or /about-us):
      - Company mission/vision
      - Company story
      - Founded date
      - Location/offices
      - Team size indicators

   C. TEAM/LEADERSHIP PAGE (if exists):
      - Executive team members
      - Their titles and backgrounds
      - LinkedIn links if available

   D. PRICING PAGE (if public):
      - Pricing tiers
      - Feature comparison
      - Enterprise option
      - Free trial availability

   E. CAREERS PAGE:
      - Open positions
      - Team size indicators
      - Engineering vs Sales ratio
      - Growth signals

   F. BLOG/RESOURCES:
      - Content topics
      - Publishing frequency
      - Target audience

3. Look for signals:
   - Are they growing? (many job openings)
   - What's their ICP? (testimonials, case studies)
   - What problems do they solve?
   - Who are their competitors? (comparison pages)
</instructions>

<output_format>
Return a JSON object:
{{
  "source": "website",
  "domain": "{domain}",
  "company_found": true/false,
  "positioning": {{
    "tagline": "Main headline/tagline",
    "value_proposition": "Core value prop",
    "target_audience": "Who they sell to",
    "key_features": ["feature 1", "feature 2"],
    "pricing_model": "freemium/subscription/enterprise"
  }},
  "company_info": {{
    "name": "Company Name",
    "founded": "2018",
    "location": "San Francisco, CA",
    "mission": "Mission statement..."
  }},
  "team": {{
    "team_size_estimate": "50-100",
    "leadership": [
      {{
        "name": "Name",
        "title": "CEO",
        "linkedin_url": "https://linkedin.com/in/..."
      }}
    ]
  }},
  "pricing": {{
    "has_public_pricing": true,
    "tiers": [
      {{"name": "Starter", "price": "$29/mo"}},
      {{"name": "Pro", "price": "$99/mo"}},
      {{"name": "Enterprise", "price": "Contact"}}
    ],
    "free_trial": true
  }},
  "careers": {{
    "total_openings": 15,
    "departments": {{
      "Engineering": 8,
      "Sales": 4,
      "Marketing": 3
    }},
    "growth_signal": "high"
  }},
  "content": {{
    "blog_frequency": "weekly",
    "main_topics": ["topic 1", "topic 2"],
    "case_studies": ["Company A", "Company B"]
  }},
  "competitive_intel": {{
    "competitors_mentioned": ["Competitor 1", "Competitor 2"],
    "differentiators": ["differentiator 1"]
  }}
}}
</output_format>
"""


# =============================================================================
# PROMPT GENERATION FUNCTIONS
# =============================================================================

def get_linkedin_enrichment_prompt(
    name: str = None,
    company: str = None,
    email_domain: str = None,
    linkedin_url: str = None,
) -> EnrichmentPrompt:
    """Generate a LinkedIn enrichment prompt."""
    return EnrichmentPrompt(
        name=f"linkedin_enrich_{name or 'unknown'}",
        description=f"Enrich lead from LinkedIn: {name} at {company}",
        prompt=LINKEDIN_PERSON_ENRICHMENT.format(
            name=escape_xml(name or ""),
            company=escape_xml(company or ""),
            email_domain=escape_xml(email_domain or ""),
            linkedin_url=escape_xml(linkedin_url or ""),
        ),
        source="linkedin",
        priority=10,
        requires_auth=True,
    )


def get_crunchbase_enrichment_prompt(
    company_name: str,
    domain: str = None,
) -> EnrichmentPrompt:
    """Generate a Crunchbase enrichment prompt."""
    return EnrichmentPrompt(
        name=f"crunchbase_enrich_{company_name}",
        description=f"Enrich company from Crunchbase: {company_name}",
        prompt=CRUNCHBASE_COMPANY_ENRICHMENT.format(
            company_name=escape_xml(company_name),
            domain=escape_xml(domain or ""),
        ),
        source="crunchbase",
        priority=8,
        requires_auth=False,
    )


def get_g2_enrichment_prompt(
    company_name: str,
    domain: str = None,
) -> EnrichmentPrompt:
    """Generate a G2 tech stack enrichment prompt."""
    return EnrichmentPrompt(
        name=f"g2_enrich_{company_name}",
        description=f"Enrich tech stack from G2: {company_name}",
        prompt=G2_TECH_STACK_ENRICHMENT.format(
            company_name=escape_xml(company_name),
            domain=escape_xml(domain or ""),
        ),
        source="g2",
        priority=6,
        requires_auth=False,
    )


def get_twitter_enrichment_prompt(
    name: str = None,
    company: str = None,
    twitter_handle: str = None,
) -> EnrichmentPrompt:
    """Generate a Twitter enrichment prompt."""
    return EnrichmentPrompt(
        name=f"twitter_enrich_{name or twitter_handle}",
        description=f"Enrich from Twitter: {name or twitter_handle}",
        prompt=TWITTER_PROFILE_ENRICHMENT.format(
            name=escape_xml(name or ""),
            company=escape_xml(company or ""),
            twitter_handle=escape_xml(twitter_handle or ""),
        ),
        source="twitter",
        priority=5,
        requires_auth=False,
    )


def get_github_enrichment_prompt(
    name: str = None,
    company: str = None,
    email_handle: str = None,
) -> EnrichmentPrompt:
    """Generate a GitHub enrichment prompt."""
    return EnrichmentPrompt(
        name=f"github_enrich_{name or email_handle}",
        description=f"Enrich from GitHub: {name}",
        prompt=GITHUB_PROFILE_ENRICHMENT.format(
            name=escape_xml(name or ""),
            company=escape_xml(company or ""),
            email_handle=escape_xml(email_handle or ""),
        ),
        source="github",
        priority=4,
        requires_auth=False,
    )


def get_website_enrichment_prompt(
    domain: str,
    company_name: str = None,
) -> EnrichmentPrompt:
    """Generate a company website enrichment prompt."""
    return EnrichmentPrompt(
        name=f"website_enrich_{domain}",
        description=f"Enrich from website: {domain}",
        prompt=COMPANY_WEBSITE_ENRICHMENT.format(
            domain=escape_xml(domain),
            company_name=escape_xml(company_name or ""),
        ),
        source="website",
        priority=7,
        requires_auth=False,
    )


def generate_enrichment_prompts_for_lead(lead_data: dict) -> list[EnrichmentPrompt]:
    """
    Generate all relevant enrichment prompts for a lead.
    
    Args:
        lead_data: Dictionary containing:
            - name: Person's name
            - email: Email address
            - company_name: Company name
            - company_domain: Company website domain
            - linkedin_url: LinkedIn profile URL (optional)
            - twitter_handle: Twitter handle (optional)
    
    Returns:
        List of EnrichmentPrompt objects, sorted by priority
    """
    prompts = []
    
    name = lead_data.get("name")
    email = lead_data.get("email")
    company_name = lead_data.get("company_name")
    company_domain = lead_data.get("company_domain")
    linkedin_url = lead_data.get("linkedin_url")
    twitter_handle = lead_data.get("twitter_handle")
    
    # Extract email handle and domain
    email_handle = email.split("@")[0] if email and "@" in email else None
    email_domain = email.split("@")[1] if email and "@" in email else None
    
    # LinkedIn enrichment (highest priority)
    if name or linkedin_url:
        prompts.append(get_linkedin_enrichment_prompt(
            name=name,
            company=company_name,
            email_domain=email_domain,
            linkedin_url=linkedin_url,
        ))
    
    # Company website enrichment
    domain = company_domain or email_domain
    if domain:
        prompts.append(get_website_enrichment_prompt(
            domain=domain,
            company_name=company_name,
        ))
    
    # Crunchbase enrichment
    if company_name:
        prompts.append(get_crunchbase_enrichment_prompt(
            company_name=company_name,
            domain=domain,
        ))
    
    # G2 tech stack enrichment
    if company_name:
        prompts.append(get_g2_enrichment_prompt(
            company_name=company_name,
            domain=domain,
        ))
    
    # Twitter enrichment
    if name or twitter_handle:
        prompts.append(get_twitter_enrichment_prompt(
            name=name,
            company=company_name,
            twitter_handle=twitter_handle,
        ))
    
    # GitHub enrichment (for technical leads)
    if name or email_handle:
        prompts.append(get_github_enrichment_prompt(
            name=name,
            company=company_name,
            email_handle=email_handle,
        ))
    
    # Sort by priority (highest first)
    prompts.sort(key=lambda p: p.priority, reverse=True)
    
    return prompts
