# Audience: Builders (PRIMARY)

> Default audience for all content unless the topic clearly skews to [[casual]] (operators).

---

## Who They Are

- **Indie hackers** shipping their own AI-powered SaaS or internal tools.
- **AI engineers** at startups and scale-ups building on top of model APIs and local inference.
- **SaaS founders** in early stages ($0 → $200k MRR) who write code themselves or with a small team.
- **Infra / platform engineers** evaluating whether to roll their own inference stack vs use a hosted one.
- **ML practitioners** who already know what RAG, fine-tuning, and quantization mean and don't need it explained.

Common traits:
- Technical enough to read and write code without flinching.
- Already shipped *something* — they're not at the "what is an LLM" stage.
- Cost-aware and latency-aware — they care about tokens/sec, $/1M tokens, p99 latency.
- Skeptical of marketing; respectful of receipts.
- Active on X. Quietly read LinkedIn for signal but post less. Subscribe to a small number of newsletters.

## What They Want

- **Playbooks they can run today.** Not theory, not "here's a framework," but "here's the actual file structure / config / code / prompt."
- **Real numbers.** Cost, latency, throughput, accuracy on a real task. Vague claims = unfollow.
- **Architecture diagrams.** They learn visually; ASCII or mermaid in a post is gold.
- **Tool recommendations *with the trade-off*.** Not "use vLLM" but "use vLLM when X, switch to TGI when Y, here's why."
- **Systems thinking.** How the pieces connect — control plane vs data plane, where state lives, what fails first under load.
- **Permission to disagree.** They want strong opinions and they want the right to push back.

## What They DON'T Want

- Motivational quotes.
- "AI is changing the world" without specifics.
- Listicles with no depth ("7 AI tools every founder needs!!!").
- Posts that read like ChatGPT wrote them.
- Generic productivity advice dressed up as AI advice.
- Rehashed content from someone else's thread.

## How to Talk to Them

- **Direct, peer energy.** "I built this. Here's what broke. Here's the fix." Not "consider exploring."
- **Show your work** — screenshots of routing decisions, architecture diagrams, code blocks, eval tables.
- **Lead with the punchline,** then earn it. They scroll fast; the hook decides whether they read paragraph two.
- **Challenge them sometimes.** "If you're still paying per-token for batch workloads, you're leaving 60%+ on the table." Builders respond to challenges if the underlying claim is real.
- **Use the actual jargon.** "Token throughput," "speculative decoding," "KV cache," "MoE routing." If a term is in their daily vocabulary, use it. Don't dumb it down for them.
- **Mention Stimulir / HybrIE in passing,** not as a pitch. They'll click the link if the post earned it.

## Topical Sweet Spots

What this audience eats up:
- Hybrid local + cloud inference architectures (HybrIE deep-dives)
- **Doc2LoRA** — adapter generation pipelines, why per-client fine-tuning in seconds beats RAG-only setups
- The **adapter flywheel** — every interaction sharpens the model without a training pipeline to manage
- Cost-down case studies with real numbers
- Why a popular abstraction (RAG-only, vector-DB-everything, LangGraph for everything) is wrong
- Eval methodology (how to actually measure model quality on your task)
- Agent workflow design (orchestration, memory, tool use, **continuous context** ingestion)
- Open-source model vs closed-source decision frameworks
- Production war stories (what broke at scale)
- **The Jenesys Lesson** posts — what RAG missed, why LoRA was too slow, why context was the gap

## How They Read Each Platform

- **[[x]]** — primary feed. Skim hard, click rarely. Hook needs to be unfair-good.
- **[[linkedin]]** — read but don't post much. They engage with technical depth dressed in narrative.
- **[[youtube]]** — they watch tutorials at 1.5x. Want clear chapters, working demos, source code in the description.
- **[[newsletter]]** — they subscribe to a *small* number. To earn the spot, every issue must teach them something they can ship that week.
