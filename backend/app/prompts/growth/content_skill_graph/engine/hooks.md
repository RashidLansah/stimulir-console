# Hook Formulas

> 70% of post performance is decided in the first line. Pick the right hook formula for the topic AND the platform. Adapt delivery via [[platform-tone]].

---

## Hook Categories

Each category has a formula, the platforms where it works best, and Stimulir-flavored examples.

---

### 1. The Playbook Hook

**Formula:** `Here's [N] [steps / decisions / tradeoffs] to [outcome]:`

- **Best on:** [[x]] (thread opener), [[linkedin]] (multi-paragraph), [[youtube]] (title)
- **Avoid on:** [[threads]] (too declarative), [[tiktok]] (too long)

Examples:
- "here's 5 architecture decisions that cut our inference cost from $14k/mo to $2.1k/mo:"
- "Here's the 3-question framework I use to decide local vs cloud inference for any AI workload:"
- "How to Build a Hybrid Inference Router (Step-by-Step)" — YouTube title

---

### 2. The Proof Hook

**Formula:** `[Before metric] → [after metric] in [timeframe], [optional: doing X]`

- **Best on:** [[x]], [[linkedin]], [[newsletter]] subject lines
- **Why it works:** specific numbers = trust. Generic = scroll.

Examples:
- "$14k/mo OpenAI bill → $2.1k/mo in 11 weeks. didn't lose accuracy. here's the routing logic:"
- "p99 latency: 1,840ms → 380ms after we moved 60% of inference local. the missing piece nobody talks about:"
- "0 → 7 active workspace verticals on Stimulir in 90 days. what we cut, what we doubled down on."

---

### 3. The Contrarian Hook

**Formula:** `You don't need [conventional thing]. You need [this instead].` OR `Stop [doing common thing]. Start [doing this].`

- **Best on:** [[x]], [[threads]], [[linkedin]]
- **Why it works:** disagreement is the strongest engagement signal. Has to be a *defensible* contrarian take, not contrarian for clicks.

Examples:
- "you don't need 12 LLM tools. you need 1 router that knows which model + which compute for which task."
- "stop measuring AI quality with vibes. start measuring it with task-level evals on YOUR data, not someone's benchmark."
- "RAG is the wrong abstraction for most enterprise problems. here's what actually works:"
- "AI will not replace SaaS. it will operate SaaS. the winning platform won't have the most agents — it'll have the best adaptive execution layer."
- "your AI has amnesia. every session starts from zero. the fix isn't a better model — it's context infrastructure that compounds."

---

### 4. The Replacement Hook

**Formula:** `I replaced [expensive / complex thing] with [simple thing]`

- **Best on:** [[x]], [[tiktok]] (first 2 sec), [[instagram]] slide 1
- **Why it works:** transformation framing is universal. Pairs perfectly with a screen recording showing the old vs new.

Examples:
- "I replaced 4 SaaS subscriptions with one Stimulir workspace. here's what we cut and why:"
- "I replaced our $4k/mo OpenAI batch jobs with a local M3 Max running quantized models. here's the latency/cost comparison:"
- "We Replaced Our 11-Tool AI Stack With a Single Control Layer" — Instagram slide 1

---

### 5. The Discovery Hook

**Formula:** `I just found [unexpected / valuable thing]. [Why it matters in one line.]`

- **Best on:** [[x]] (short take), [[threads]]
- **Why it works:** scarcity / novelty signal. Don't overuse — once a week max or it loses force.

Examples:
- "I just found a way to route between local and cloud inference based on prompt sensitivity, automatically. it's one config file. ↓"
- "I just realized: the actual moat in AI isn't the model. it's the routing layer above it."

---

### 6. The Behind-the-Scenes Hook

**Formula:** `I run / built [impressive thing] and [surprising method]`

- **Best on:** [[x]], [[linkedin]], [[youtube]] titles, [[newsletter]] subject lines
- **Why it works:** human curiosity about how something is actually done.

Examples:
- "I run a hybrid inference engine across 3 machines and 2 clouds. zero kubernetes. here's how:"
- "We built Stimulir's whole knowledge graph in plain markdown and SQLite for the first 6 months. here's why we didn't reach for Neo4j:"
- "Doc2LoRA generates a per-client model adapter in 11 seconds. at Jenesys this took us 3 weeks. here's what changed:"
- "Trained as a Vet Surgeon. Became an AI Engineer. Here's the throughline that built Stimulir." (LinkedIn / Newsletter)
- "Raised £2.6M at Jenesys. Hit an 85% accuracy ceiling. Here's exactly why — and what I built next." (Newsletter subject)

---

### 7. The Anti-Pattern Hook

**Formula:** `[Common mistake] is why [outcome you don't want]. here's the fix.`

- **Best on:** [[x]], [[linkedin]], [[newsletter]]
- **Why it works:** identifies a pain the reader already feels.

Examples:
- "spending more on prompt engineering than on evals is why your AI features feel flaky. here's the fix:"
- "treating every inference call the same is why your AI bill is 6x what it should be. here's how routing changes the math:"

---

### 8. The Architecture Reveal Hook

**Formula:** `[System name] explained in [N] [diagrams / sentences / files]:`

- **Best on:** [[x]] (thread), [[linkedin]], [[youtube]] thumbnail concept
- **Why it works:** technical audience loves under-the-hood views.

Examples:
- "HybrIE explained in 4 diagrams. (no jargon, no fluff.)"
- "Stimulir's agent orchestration in 6 files. yes, that's all of it."

---

## Hook Selection Matrix

| Topic Type | Recommended Hook |
|------------|------------------|
| Cost/efficiency story | Proof, Replacement |
| Technical deep-dive | Playbook, Architecture Reveal |
| Opinion/take | Contrarian, Anti-Pattern |
| Discovery/news | Discovery, Behind-the-Scenes |
| Tutorial / how-to | Playbook, Architecture Reveal |
| Case study | Proof, Behind-the-Scenes |

## Format ↔ Hook Pairing

Hook choice is constrained by the format you're writing in. See [[content-types]] for full format definitions. Quick pairing:

- **Thread / Long-form Tweet** → Playbook, Proof, Architecture Reveal
- **Carousel / Slide Post** → Replacement, Proof (slide 1), Discovery
- **Short Video** → Replacement, Contrarian (must land in 2 sec)
- **Long Video** → Playbook, Behind-the-Scenes (in title)
- **Long-Form Text** → Behind-the-Scenes, Proof, Anti-Pattern
- **Short Take** → Contrarian, Discovery

## Per-Platform Hook Defaults

- **[[x]]:** Contrarian, Proof, Replacement
- **[[linkedin]]:** Proof, Behind-the-Scenes, Playbook
- **[[youtube]] titles:** Playbook, Architecture Reveal, Behind-the-Scenes
- **[[newsletter]] subject lines:** Behind-the-Scenes, Proof, Anti-Pattern
- **[[instagram]] slide 1:** Replacement, Proof
- **[[tiktok]] first 2 sec:** Replacement, Contrarian

## Rules

1. **Test 2–3 hooks per topic** before committing. Write all candidates, pick the strongest.
2. **Hook for [[x]] is almost never the same hook for [[linkedin]].** Rewrite, don't reuse.
3. **Update this file weekly.** Track which hook types perform on each platform. Promote winners, retire losers.
4. **Banned hook patterns:** anything starting with "Did you know…" or "Imagine if…" or "What if I told you…" — vague + cliché.
5. **The hook must pay off.** If the post doesn't deliver on the hook's promise within 2 paragraphs, the hook is dishonest. Rewrite the post or rewrite the hook.

---

## Performance Tracking (update weekly)

| Week | Best-performing hook type | Platform | Notes |
|------|---------------------------|----------|-------|
|      |                           |          |       |

*Fill this in as the system runs. Patterns will emerge in 4–6 weeks.*
