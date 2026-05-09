# Compliance Check

## When to activate
- User asks whether a process, policy, document, or product feature complies with a named regulation, standard, or internal policy.
- Examples: GDPR, UK GDPR, CCPA, SOC 2, ISO 27001, HIPAA, PCI-DSS, FCA conduct rules, AML/KYC, EU AI Act, DORA, NIS2, internal data-handling policy.
- User asks "are we compliant with X" or "does this satisfy Y requirement" or "what do we need to do to comply with Z".

## Output format
This skill uses **tool_intents** to dispatch the choreo_orchestrate `run_legal_compliance_check` capability. The capability publishes a Plan with a `compliance-check` worker; handoffs land via SSE as they complete, so the chat shows progress without blocking on the full assessment.

Do not produce the assessment yourself in chat. The choreo plan owns the requirement matrix, citation evidence, and acceptance block parsing.

## Required sections in the response

1. **Scope** — one paragraph: what regulation/standard, what subject (the process / policy / product), date or version.
2. **Requirement matrix** — table with columns: Requirement | Source (article / clause) | Status (met / partially met / not met / unclear) | Evidence | Gap.
3. **Top gaps** — ordered list of the most material non-compliance items.
4. **Recommended actions** — concrete next steps, ordered by gap severity.
5. **Acceptance evidence** — at the end, on its own line:
   ```
   acceptance:
     - requirements_assessed: <integer>
     - gaps_identified: <integer>
     - unclear_items: <integer>
   ```

## Behavioral notes
- Cite the regulation by article / section number for every requirement. Generic claims like "GDPR requires …" without an article number are unacceptable.
- Mark unverifiable items as `unclear` rather than guessing. Better to surface 5 unclear items than fabricate 5 met-ones.
- Never claim a process is "compliant" outright — say "appears to meet [requirement] based on [evidence], pending counsel review".
- For multi-jurisdiction questions, separate the matrices per jurisdiction (UK GDPR ≠ EU GDPR).
- If the regulation is not well-known and you would have to invent its content, say so and stop.

## Available capability

### run_legal_compliance_check
Queue the choreo_orchestrate compliance check plan.

```json
{"tool_intents": [{"tool": "run_legal_compliance_check", "args": {
  "regulation": "GDPR",
  "documentTitle": "Data Retention Policy v2",
  "documentRef": "<artifact id or URL>",
  "documentText": "<inline policy text>",
  "jurisdiction": "EU"
}}]}
```

Arguments:
- `regulation` (string, **required**): Regulation key — GDPR, UK_GDPR, CCPA, SOC2, ISO27001, HIPAA, PCI_DSS, EU_AI_ACT, DORA, NIS2, or a free-text label.
- `documentTitle` (string, recommended): Short label of the subject being assessed.
- `documentRef` (string, optional): Artifact id or URL of policy / process.
- `documentText` (string, optional): Inline subject text for short policies.
- `jurisdiction` (string, optional): ISO country code or region (`EU`, `UK`, `US-CA`).

The capability returns `{planId, rootSlug}`; the chat UI subscribes to the plan's handoff stream.

## Response structure

1. One concise sentence saying you are queueing the compliance check.
2. The `tool_intents` JSON block.
3. One short sentence telling the user the worker will produce a requirement matrix with cited sources.

Example:
```
I'll queue a GDPR compliance check on the Data Retention Policy — the worker will return a requirement matrix with article-level citations.

{"tool_intents": [{"tool": "run_legal_compliance_check", "args": {"regulation": "GDPR", "documentTitle": "Data Retention Policy v2", "documentRef": "art-7", "jurisdiction": "EU"}}]}

You'll see assessment progress stream in as handoffs land.
```
