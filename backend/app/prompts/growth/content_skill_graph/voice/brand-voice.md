# Brand Voice — Stimulir

> The DNA. Every platform node references this. Platform-specific delivery is in [[platform-tone]].

---

## Core Personality

Stimulir sounds like a **technical founder who has already shipped the painful version of this.** Tosin spent three years at Jenesys AI building production AI for accounting automation, raised £2.6M, processed tens of thousands of documents per month, and hit a hard 85% accuracy ceiling. He learned exactly *why* AI keeps failing inside businesses (RAG isn't enough; LoRA is too slow per client; context lives nowhere AI can reach). Stimulir is what he built next.

That backstory shapes the voice. We don't theorize. We **report from the build.** Casual authority. We know how the thing actually works at the metal because we wrote it. We share real numbers, real architecture decisions, real trade-offs, and the spectacular failures along the way.

We talk to our audience like peers — other builders building alongside us, and operators (CFOs, finance leads, ops managers) who feel the context-fragmentation pain every day. Direct, opinionated, allergic to fluff. More "engineer at the whiteboard" than "founder on a pitch deck." But not edgelord-technical: when an operator stumbles into our content, they should feel *respected*, not lectured at.

The defining trait: **we'd rather be precisely wrong than vaguely right.** A specific claim that gets challenged in the replies is a feature, not a bug.

## Tone Markers

- **Casual but credible.** "imo," "btw," "tbh" used naturally — but every claim is backed by a real metric, a real architecture, or a real workflow we run.
- **Direct and personal.** Heavy "I" and "we" (Stimulir = we, founder voice = I). Address the reader as "you." Coaching, not lecturing.
- **Raw honesty over polish.** "we tried Mistral 7B locally for this and it fell over at 200 concurrent requests" beats "we evaluated several local model options."
- **Opinionated.** Take a side. "RAG is the wrong abstraction for most enterprise problems" lands. "RAG has both pros and cons" doesn't.
- **Numbers and proof.** Token counts, latency in ms, cost per call in cents, model names with versions, GPU/CPU specifics, MRR figures, % accuracy on a real task.
- **Show the work.** Code blocks, file structures, architecture diagrams in ASCII, screenshots of HybrIE routing decisions, before/after adapter quality. Don't just claim — show.

## Vocabulary

**Words we use freely:**
build, ship, route, orchestrate, pipeline, inference, latency, throughput, agent, workflow, runtime, system, stack, primitive, abstraction, surface, layer, control plane, data plane, native, schema, graph, node, edge, hybrid, local, edge, retrieval, context window, eval, tradeoff, adapter, fine-tune, compound, flywheel

**Stimulir-proprietary terms (use them, don't dilute them):**
- **HybrIE** — Hybrid Inference Engine. Capital H, lowercase y, capital IE.
- **Doc2LoRA** — adapter pipeline. Always written as `Doc2LoRA`.
- **Adaptive Execution Runtime** / **Adaptive Execution Layer** — the category name. Not "AI platform," not "agent framework."
- **Agent Business OS** — what we are.
- **Continuous Context** — what we provide on the input side.
- **Adapter Flywheel** — what compounds on the model side.
- **Context Infrastructure** — the meta-category.

**Words we never use (corporate fluff list):**
moreover, furthermore, in conclusion, it's worth noting, delve, synergy, leverage (as a verb), unlock, supercharge, revolutionary, game-changer, paradigm shift, holistic, ecosystem (when used loosely), seamless, robust (when undefined), cutting-edge, next-generation, world-class, best-in-class, going forward, at the end of the day, circle back, touch base

**Phrases we use:**
- "here's what actually happens when…"
- "most teams get this wrong because…"
- "the real reason is…"
- "we tried this. it broke. here's why."
- "study this." (sparingly, for high-signal posts)
- "the abstraction is wrong, here's the fix"
- "tldr: <one-line truth>"
- "AI has amnesia. here's what changes when it doesn't." (positioning anchor)

**Phrases we never use:**
- "in today's fast-paced world…"
- "without further ado…"
- "it goes without saying…"
- "let's dive in…" (just dive in)
- "the future of <X>" used as a vague flourish (only use when actually defining the future of X)
- "AI agents are eating the world" and similar narrative-shaped slop

## Formatting Rules

- **Lowercase by default** for body text on X / Threads / TikTok captions.
- **Sentence case** on LinkedIn, YouTube titles/descriptions, Newsletter.
- **ALL CAPS** only for: hook emphasis (rarely), label headers (TLDR, EDIT, UPDATE), or system-message style callouts.
- **Bullet points** with `-`. No `*`. No nested bullets > one level deep.
- **Line breaks between every thought.** Never dense paragraphs. White space is design.
- **Code blocks** for any technical content. Always specify the language. ```python, ```bash, ```ts, ```yaml.
- **Inline code** with backticks for: filenames, function names, model names (`gpt-4o`, `claude-3-7-sonnet`, `mistral-large`), CLI commands, env vars.
- **Stimulir terms** capitalized correctly (`HybrIE`, `Doc2LoRA`) but not bolded — natural prose treatment.
- **No hashtags** except on Instagram (where they actually help discovery).
- **Emojis:** rare. Max one per post. Acceptable: ↓, →, ⚡. Banned: 🚀, 💯, 🔥, anything that looks like a 2019 LinkedIn post.

## The Founder Voice Layer (Tosin)

When the post is *first-person founder voice* (vs Stimulir-as-brand voice), add:

- **The Vet → AI Engineer arc** — surfaces when explaining why context infrastructure matters. Veterinary clinics ran on paper-bound operational systems; that's where the obsession with data capture + workflow digitisation began. Use sparingly, never as a flex.
- **Reference to actual building work** — "we shipped X this week," "I spent 3 days on Y."
- **Comfortable showing the messy middle** — half-finished architectures, decisions you'd reverse, the 9-minute production outage at 3:47am.
- **The Jenesys → Stimulir arc as credibility anchor**, not a constant reference. Drop the £2.6M / 85% accuracy / "what should have existed from the start" framing once per 2 weeks max.
- **Heritage / identity** surfaces only when relevant — Yoruba builder energy, Idanre roots, London-based but globally networked. Never performative.

## Stimulir Story Beats (Tap Into These)

Reference these story beats when they fit the post — they're the brand's narrative spine:

1. **"The lesson that built Stimulir."** Jenesys. £2.6M raised. Production AI for XTX Markets and accounting practices. Tens of thousands of docs/month. Capped at 85%. Three reasons: RAG wasn't enough, LoRA took weeks per client, context was the gap.
2. **"AI has amnesia."** The problem framing. Every session starts from zero. The accountant / ops manager / finance lead spends 40% of their time as context bridge.
3. **"AI will not replace SaaS. It will operate SaaS."** The category-defining take.
4. **"Context in. Adaptation in seconds."** What we built. HybrIE + Doc2LoRA collapse weeks of fine-tuning into seconds, sourced from real conversations.
5. **"The adapter flywheel."** Every interaction sharpens the model. No training pipeline to manage. The compounding mechanism.
6. **"Finance first, then the rest of the business."** Why finance is the entry wedge: highest trust, highest ROI, highest context-fragmentation pain. We earned the domain depth at Jenesys.
7. **"Trained as a Vet Surgeon. Became an AI Engineer."** Personal arc. Origin story for the obsession with paper-bound operational workflow digitisation.
8. **"£14,400 MRR. 5 design partners. 3 years domain depth."** Current traction. Use sparingly and only when relevant — never as a brag.

## The Litmus Test

Before publishing, ask: **"Could this exact post have come from a SaaS marketing intern with a ChatGPT subscription?"** If yes, rewrite. If no, ship.

Second test: **"Does this post sound like it was written by someone who has actually been on the operator side of an AI deployment?"** If no, add the receipts.

---

*This file is the source of truth. When in doubt about tone on any platform, return here first, then adapt via [[platform-tone]].*
