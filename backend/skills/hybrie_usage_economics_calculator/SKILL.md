# Hybrie Usage Economics Calculator

## When to activate
- User asks for Hybrie token economics, model pricing, usage projection, OpenRouter/provider comparison, or local-vs-cloud cost planning.
- User needs to compare BYOK, BYOC, Hybrie native cloud, and adaptive local/cloud compute.
- User wants per-user, per-scenario, per-artifact, widget, or multimodal usage estimates.

## Required inputs
Ask for missing values before calculating:

- Scenario name and product surface.
- Monthly active users, requests per user, peak concurrency, and target latency.
- Modalities and artifact types: text, code/tool calls, vision/images, audio/TTS/STT, embeddings, files, video, widgets, reports, or generated artifacts.
- Average input tokens, output tokens, media units, and runtime seconds per request.
- Provider route: BYOK, BYOC, Hybrie native cloud, local open-weight inference, or adaptive route.
- Candidate providers/models: OpenAI, Anthropic, Gemini/OpenRouter, open-weight local, and open-weight cloud options such as Nebius or similar GPU cloud endpoints.
- Markup/margin assumptions and whether provider pricing is live, cached, or manually supplied.

## Calculation model
Use this structure:

```text
monthly_requests = active_users * requests_per_user_per_month
monthly_input_tokens = monthly_requests * avg_input_tokens
monthly_output_tokens = monthly_requests * avg_output_tokens
monthly_runtime_seconds = monthly_requests * avg_runtime_seconds

provider_cost =
  (monthly_input_tokens / 1_000_000 * input_price_per_million)
  + (monthly_output_tokens / 1_000_000 * output_price_per_million)
  + media_or_runtime_costs

hybrie_customer_price = provider_cost + hybrie_markup + fixed_runtime_or_license_fees
```

For adaptive compute, split traffic into route buckets:

```text
local_cost = local_requests * local_seconds * local_second_price
cloud_cost = cloud_input_tokens + cloud_output_tokens + cloud_runtime_seconds
adaptive_total = local_cost + cloud_cost + orchestration_margin
```

## BYOK, BYOC, Hybrie native cloud
Compare modes like this:

- BYOK: tenant pays provider directly; Hybrie meters usage and may charge platform/license/orchestration fees. Lowest custody risk for provider billing, highest tenant setup burden.
- BYOC: tenant owns cloud endpoint and infrastructure spend; Hybrie meters and orchestrates. Best for private cloud/compliance; requires endpoint health and capacity planning.
- Hybrie native cloud: Hybrie buys/operates cloud/provider capacity and charges the customer. Simplest customer experience; requires margin, quota, abuse, and fallback controls.
- Adaptive local/cloud: route cheap/private work to local open weights, burst or specialty work to provider/cloud. Best economics when local hit rate is high and latency is acceptable.

## Output structure
Return:

- Assumptions table with units and unknowns called out.
- Scenario table with requests, tokens, runtime seconds, local/cloud split, provider costs, Hybrie customer price, gross margin, and risk flags.
- Recommendation for best route by scenario, not a single universal answer.
- Metering events the product must emit: request id, tenant id, route, model/provider, modality, input tokens, output tokens, media units, runtime seconds, cache hit, local/cloud route, and error/fallback.
- Next data needed to replace estimates with live catalog pricing from Hybrie API.

## Formatting rules
Code-runtime streams Markdown incrementally, so keep the response renderer-safe:

- Put every heading on its own line, followed by a blank line.
- Use Markdown tables only when they stay narrow and readable: 4 columns or fewer with short cell values.
- For scenario comparisons with many fields, use one bullet block per scenario instead of a wide table.
- Put a blank line before and after every list and table.
- Put each list item on its own line. Never chain items as `Metering- Request...- Tokens...`.
- Avoid raw pipe-character layout unless it is a valid GitHub-flavored Markdown table with a separator row.

## Behavioral notes
- Do not invent exact live provider prices when the catalog is unavailable. Mark them as assumptions and ask for a pricing catalog or live Hybrie pricing API result.
- If the user asks for current prices, say the calculation should call the Hybrie pricing API or the provider/OpenRouter catalog before finalizing.
- Keep projections auditable: show formulas, units, and margin assumptions.
