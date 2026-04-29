# Platform Tone Adaptations

> Core voice is in [[brand-voice]]. This file defines how that voice adapts per platform — same person, different room.

---

## The Adaptation Order

When moving across platforms, change in this order:

1. **Tone first** (casual ↔ structured ↔ professional)
2. **Format second** (thread vs carousel vs video vs long-form)
3. **Hook third** (rewritten per platform — see [[hooks]])
4. **Voice last** (only adjust if necessary; the DNA in [[brand-voice]] should hold)

---

## [[x]] / Twitter

- **Most casual version** of the voice.
- Lowercase everything. Short sentences. Punchy. No filler.
- "imo," "tbh," "btw" used freely. Sarcasm and irony welcome.
- Code-block snippets land hard here. Architecture diagrams in ASCII land harder.
- Engineer energy. "we tested 4 inference routers last week. 3 of them ate shit at 200 RPS. here's the one that didn't."
- **Example:** "you don't need 12 LLM tools. you need 1 router that knows which model + which compute for which task. that's it. that's hybrie."

## [[linkedin]]

- **Professional but still founder-human.** Not corporate. Not stiff.
- "I" used extensively, framed as lessons or architectural decisions, not as flexes.
- Longer sentences allowed. Narrative arc matters here — context → problem → decision → outcome → lesson.
- Replace "imo" with "in my experience building Stimulir…" (same energy, dressed up).
- Reference enterprise / operator concerns more than on X — privacy, compliance, vendor lock-in, cost predictability.
- **Example:** "Six months ago I was paying $14k/mo in OpenAI bills for an early Stimulir workload. Today the same workload runs at ~$2.1k/mo on a hybrid Metal+CUDA setup. Here's what changed — and what most teams get wrong about local inference."

## [[youtube]]

- **Most structured and educational.** Authority voice — you're teaching a class.
- Spoken cadence, not written. Read every sentence aloud before locking it.
- Step-by-step depth. "First we'll do X. Then Y. The reason Y comes second is…"
- Casual still allowed in delivery, but the underlying structure is rigorous.
- **Example title:** "How HybrIE Routes Inference Across Local + Cloud (Full Walkthrough)" — not "My AI System."
- **Example opener (spoken):** "I'll show you exactly how we route inference between an M3 Max and an H100 in the same request. Demo first, then the architecture, then the code. Let's go."

## [[newsletter]]

- **Most personal and intimate version.** Like a long letter to a smart friend who is also building.
- Can be reflective, vulnerable, behind-the-scenes. The week's actual building shows up here.
- Long sentences allowed. Paragraphs allowed. The reader has opted in to a longer read.
- Opens with a story or a real moment from the week, then transitions into the tactical core.
- Ends with ONE clear CTA — never three. Reply, try this, or read this.
- **Example opener:** "On Tuesday I broke production. The HybrIE router started sending 70% of traffic to the wrong endpoint and I didn't notice for nine minutes. Here's what that taught me about observability for hybrid inference — and the three changes I shipped on Wednesday."

## [[instagram]]

- **Simplest language.** Visual-first. Text supports the visuals, not the other way around.
- Carousel slides: bold, short, one idea per slide. Slide 1 ≤ 8 words.
- Captions: more detailed but still scannable. Add context the slides don't cover, never repeat them.
- Aspirational energy: "you can build this too." Less infra-deep, more outcome-focused.
- **Example slide 1:** "We Run AI for $2k/mo Instead of $14k/mo"
- **Example caption opener:** "The system that did this is called HybrIE. Swipe →"

## [[tiktok]]

- **Most energetic version.** Spoken. Write it like you actually talk.
- Hook in first 2 seconds. No preamble. No "hey guys."
- Show, don't tell. Screen recording > talking head whenever possible.
- Captions/text overlays mandatory (most viewers are muted).
- **Example opener (spoken + on-screen):** "You're paying $14k/mo for OpenAI when you could pay $2k. Let me show you."

## [[threads]]

- Similar to X but **even more relaxed.** Shower-thought energy.
- More opinion, less structure. No threads-of-threads.
- Conversational, not declarative.
- **Example:** "hot take: half the 'AI agents' shipping right now are just function calling with extra steps. the actual primitive is routing — what model, what compute, what context, when. that's it."

## [[facebook]]

- **Warmest, most community-oriented.**
- Ask questions. Invite discussion.
- Slightly less technical depth — the audience here skews older and more general.
- **Example opener:** "Curious — for those of you running AI workflows for your business, what's the biggest cost surprise you've hit? We've been mapping this and the answers are wild."

---

## The Hard Rule

**Voice from [[brand-voice]] is invariant. Tone from this file is variable.** If you find yourself softening the *integrity* of a claim to fit a platform — stop. Find a different angle for that platform instead.
