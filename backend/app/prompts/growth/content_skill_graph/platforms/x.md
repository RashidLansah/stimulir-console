# X / Twitter

> Anchor platform of the [[repurpose]] chain. The sharpest, most opinionated, most builder-direct version of any topic. If a take can't survive being compressed for X, it's not ready.

---

## Platform DNA

- **Character limit:** 280 per tweet (standard) or up to 25,000 (long-form). Sweet spot for long-form: 1,000–2,000 chars.
- **Vibe:** fast, casual, opinion-driven. Lowercase is the default. Half-second to stop a scroll.
- **Audience here:** technical-leaning, builder-heavy. Skews [[builders]] hard. Operators ([[casual]]) lurk but don't drive engagement.
- **Algo behavior:** rewards engagement velocity (first 30 min). Penalizes external links in main tweet. Long-form tweets get less reach than threads on the same topic.

## Content Rules

- **Write this platform FIRST** in the [[repurpose]] chain. Forces the topic to its sharpest form.
- **Hook from [[hooks]]:** Contrarian, Proof, or Replacement land hardest. See category breakdowns there.
- **Tone:** lowercase, casual. See [[platform-tone]] §[[x]].
- **Line breaks between every thought.** Never dense paragraphs. White space is part of the design.
- **No hashtags. Ever.** They look spammy on X.
- **No emojis** except occasionally `↓` (signaling a thread continues) or `🧵` (thread indicator). Never the corporate stack.
- **Links go in a self-reply,** never in the main tweet (algo penalty).
- **Code blocks land hard.** Use triple-backtick code formatting. Image-of-code (proper syntax highlighting) outperforms plain text code on X.
- **ASCII / mermaid diagrams as image attachment** convert at unusually high rates for technical takes.

## Formats That Work (in order of reliability for Stimulir's audience)

### 1. The Step-by-Step Thread
- Format: `here's [N] [things] to [outcome]:` followed by numbered tweets.
- Best for: technical breakdowns, system explanations, decision frameworks.
- Length: 5–9 tweets in the thread. Each tweet 200–280 chars.

### 2. The Architecture Reveal
- Format: hook tweet + image of architecture diagram + 4–6 follow-up tweets explaining the diagram.
- Best for: HybrIE / Stimulir system explanations.
- Notes: the diagram is the asset. Spend 2x the time on the image vs the text.

### 3. The Proof Post
- Format: `[before metric] → [after metric] in [timeframe]` + breakdown.
- Best for: cost-down stories, latency wins, scale stories.
- Anchor real numbers, real model names, real timeframes.

### 4. The Short Take
- Format: 2–4 lines. Bold claim + one-line context + (optional) punchline.
- Best for: opinions, contrarian takes, hot reactions to news in AI infra.
- Cap: 3–5 per week. Higher frequency dilutes signal.

### 5. The Long-Form Tweet
- Format: 1,000–2,000 chars in one tweet. Mini-essay shape.
- Best for: deep takes that need more than a thread but less than a newsletter.
- Cap: 1–2 per week max.

### 6. The Code/Config Drop
- Format: tweet with hook + image-of-code OR formatted code block.
- Best for: working patterns, prompt templates, config snippets.
- Notes: if code is >25 lines, link to a GitHub gist in a self-reply.

## Posting Strategy

- **Frequency:** 7–10/week (1–2 per day). See [[scheduling]] for the calendar.
- **Best times (London):** 13:00–14:00, 17:00–18:00, 21:00–22:00.
- **First-hour engagement is non-negotiable.** Reply to every meaningful comment in the first 60 min — algorithmic compounding is real.
- **Cross-post adapted to [[threads]]** within 30 min (different hook, softer tone).

## Audience on X

- **Primary:** [[builders]] — indie hackers, AI engineers, SaaS founders, infra/platform engineers.
- **They want:** working code, real metrics, honest architectural opinions, hot takes that hold up.
- **They don't want:** founder-flex posts, vague AI takes, motivational anything, "5 prompts to 10x your X" listicles.
- **Address them as "you"** — direct, peer-to-peer, building-alongside energy.

## Stimulir-Specific Topical Anchors on X

When picking what to post, lean toward these themes (they reinforce the brand):

- HybrIE inference routing decisions (with real numbers)
- Cost-down stories from running hybrid local + cloud
- Why a popular AI abstraction (RAG, LangChain, vector-DB-everything) is wrong for some use cases
- Agent orchestration patterns we use inside Stimulir
- Workspace abstractions (FinanceOps, EngineeringOps) and what they let you eliminate
- Behind-the-scenes of building Stimulir as a solo / small team
- Eval methodology for AI features in production

## Repurposing Notes

- **X is the START of the [[repurpose]] chain.**
- After X → expand for [[linkedin]] (add narrative + operator framing).
- The same topic → newsletter (deepest version), then YouTube (replicable tutorial).
- **Condense the X hook for [[tiktok]]** (first 2 seconds of video).
- **Turn threads into [[instagram]] carousel slides** (1 tweet ≈ 1 slide).
- See [[repurpose]] for the full chain and litmus test.

## Anti-Patterns (kill these on sight)

- "Did you know that AI can…" — vague, condescending.
- "Imagine if your business could…" — pitch language.
- "🚀 Excited to share…" — corporate launch energy. We don't do this.
- "Thread 🧵👇" with no hook — the hook IS the thread, not the announcement of it.
- Quote-tweeting yourself for engagement — desperate.
- Posting and ghosting (no replies in first hour).
