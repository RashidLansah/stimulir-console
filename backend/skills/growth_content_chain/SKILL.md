# Growth Content Chain

## When to activate
- User asks to use the content engine, Content Skill Graph, or content-skill-graph.
- User wants one idea turned into platform-native content for X, LinkedIn, Substack/newsletter, YouTube, Instagram, TikTok, Threads, or Facebook.
- User asks to simulate content response across platforms.
- User asks for Substack content; treat Substack as the `newsletter` platform.
- User asks for adaptive-intelligence, scaling-law, Stimulir, HybrIE, Doc2LoRA, Adapter Flywheel, Continuous Context, or founder-narrative content in the Growth workspace.

## Trigger phrases
- "Use the content engine for this"
- "Take the Content Skill Graph for a spin"
- "Generate a content chain"
- "Turn this into X, LinkedIn, and Substack"
- "Make a Substack post and social posts"
- "Simulate this content across platforms"
- "Repurpose this founder idea across platforms"
- "Create an adaptive intelligence content chain"

## What you need
- A topic, thesis, link, or source material from the user.
- Optional platform list. If the user does not specify platforms, let the worker use its graph default.
- Optional audience, angle, anchor concept, source title, source URL, and source material.
- Business profile scope from the Growth workspace.

## Output format
This skill uses **tool_intents** to dispatch the Growth Content Skill Graph worker through Choreo.

Do not generate the platform drafts yourself in chat. The worker owns generation because it loads the repo-owned content graph assets from `backend/app/prompts/growth/content_skill_graph/`, creates a `content_chain` Growth artifact, and returns a `growth_content_chain` ext-app card with a formatted Markdown artifact.

If the user asks to research, websearch, find sources, gather evidence, or use fresh market/customer data before drafting, do not pretend the Content Skill Graph browses on its own. First dispatch the relevant Growth research/search Choreo skill (`run_choreo_growth_radar_search` for market/source discovery, `run_choreo_growth_research` for company/prospect research). Dispatch `run_choreo_growth_content_chain` only after source material, a source URL, or a clear thesis is available.

The final Markdown artifact should follow the sample chain style: front-matter-style topic/anchor/audience/run-order block, numbered platform sections, code-fenced publishable drafts, per-platform notes for scheduling/assets/response/risk/reuse, a response simulation section, litmus tests, and a ship-sequence table. If a generated draft contains its own code fence or ASCII diagram, preserve it inside the publishable draft; the renderer will use collision-safe outer fences.

## Available capability

### run_choreo_growth_content_chain
Queue the Content Skill Graph worker through Choreo to generate and simulate platform-native content artifacts.

```json
{"tool_intents": [{"tool": "run_choreo_growth_content_chain", "args": {"topic": "Adaptive intelligence is anti scaling law", "platforms": ["x", "linkedin", "newsletter"], "sourceTitle": "On the Slow Death of Scaling", "sourceUrl": "https://papers.ssrn.com/sol3/papers.cfm?abstract_id=5877662", "additionalContext": "Substack should be generated as newsletter.", "simulate": true}}]}
```

Arguments:
- `topic` (string, required): The content thesis or idea to turn into a chain.
- `angle` (string, optional): Specific editorial angle or contrarian frame.
- `audience` (string, optional): Target audience such as builders, AI engineers, founders, finance/ops operators.
- `anchor` (string, optional): Stimulir concept to connect the content to, such as Adapter Flywheel or adaptive execution runtime.
- `platforms` (array, optional): Platform ids. Use `x`, `linkedin`, `newsletter`, `youtube`, `instagram`, `tiktok`, `threads`, `facebook`.
- `sourceTitle` (string, optional): Title of source material or reference.
- `sourceUrl` (string, optional): URL of source material or reference.
- `sourceMaterial` (string, optional): Short pasted source notes. Do not serialize huge documents.
- `additionalContext` (string, optional): Any constraints, IP guardrails, or scheduling notes.
- `artifactName` (string, optional): Desired artifact title.
- `simulate` (boolean, optional): Whether to include platform-response simulation. Default true.

## Response structure

1. One concise sentence saying you are queueing the Content Skill Graph worker.
2. The `tool_intents` JSON block.
3. One short sentence telling the user the generated chain will return as a Growth artifact/card.

Example:
```
I’ll queue the Content Skill Graph worker to turn that thesis into platform-native drafts and a reusable Growth artifact.

{"tool_intents": [{"tool": "run_choreo_growth_content_chain", "args": {"topic": "Adaptive intelligence is anti scaling law", "platforms": ["x", "linkedin", "newsletter", "youtube"], "sourceTitle": "On the Slow Death of Scaling", "sourceUrl": "https://papers.ssrn.com/sol3/papers.cfm?abstract_id=5877662", "additionalContext": "Treat Substack as newsletter and keep public copy focused on Adapter Flywheel / adaptive execution runtime.", "simulate": true}}]}

The worker will post progress in chat and save the final chain in Growth artifacts.
```

## Behavioral notes
- Normalize `twitter` to `x`.
- Normalize `substack` and `email newsletter` to `newsletter`.
- If a user names platforms in prose, put only those platform ids in `platforms`.
- If a user asks for "all platforms" or "several platforms", omit `platforms` or include the full default set: `x`, `linkedin`, `newsletter`, `youtube`, `instagram`, `tiktok`, `threads`, `facebook`.
- If the user provides a source link, pass it as `sourceUrl`; if they provide a source title, pass it as `sourceTitle`.
- Include any requested artifact style, Substack/newsletter requirement, IP guardrails, citation constraints, or scheduling constraints in `additionalContext`; the worker renderer will preserve those in the final Markdown package.
- If the user asks for manual drafts without triggering the worker, ask whether they want the Growth Content Skill Graph worker or a normal chat draft.
- Do not invent worker names, artifact ids, or completion status. The capability returns those.
