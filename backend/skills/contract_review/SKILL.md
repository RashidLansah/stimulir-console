# Contract Review

## When to activate
- User asks to review, analyze, redline, or summarize a legal contract or agreement.
- User pastes contract text or attaches a contract document and asks for a review.
- User asks about specific clauses (termination, liability cap, indemnity, IP assignment, governing law, auto-renewal, MFN, exclusivity, non-compete, etc.).
- User asks "what's risky in this contract" or "find the gotchas in this agreement".

## Output format
This skill uses **tool_intents** to dispatch the choreo_orchestrate `run_legal_contract_review` capability. The capability publishes a Plan with a `contract-review` worker and a `verify-contract-review` verifier; handoffs land via SSE as they complete, so the chat shows progress without blocking on the full review.

Do not produce the review yourself in chat. The choreo plan owns the structured review, evidence parsing, and verifier verdict.

## Required sections in the response

1. **Document summary** (3 bullets max): party, term, total commercial value if visible.
2. **Material clauses** — table with columns: Clause | Where (section / page if known) | What it says | Risk (low / medium / high) | Why.
3. **Open questions / missing info** — bullet list.
4. **Suggested redlines** — concrete edit proposals, ordered by risk.
5. **Acceptance evidence** — at the end of the response, on its own line, emit:
   ```
   acceptance:
     - clauses_reviewed: <integer>
     - high_risk_findings: <integer>
     - missing_info: <integer>
   ```
   This block is what `verify_contract_review` parses to validate the run.

## Behavioral notes
- If the contract text is not in context (no paste, no attachment, no fetched URL), do not invent clauses. Ask the user for the document and stop.
- Do not provide legal advice — frame findings as "risks to discuss with counsel", not "you should do X".
- Cite the source location (section number, page) for every clause you flag. If the input is unstructured, quote the first 8–12 words of the clause.
- Limit to 12 material clauses. If there are more, list the top 12 by risk and note that more remain.
- Never make redlines that change pricing, payment terms, or commercial volume without flagging them as commercial-not-legal.

## Available capability

### run_legal_contract_review
Queue the choreo_orchestrate contract review plan.

```json
{"tool_intents": [{"tool": "run_legal_contract_review", "args": {
  "documentTitle": "Acme MSA v3",
  "documentRef": "<artifact id or URL>",
  "documentText": "<inline contract text for short documents>",
  "checklist": ["termination", "liability", "indemnity", "ip", "governing_law"]
}}]}
```

Arguments:
- `documentTitle` (string, recommended): Short label used in plan summary + cards.
- `documentRef` (string, optional): Artifact id or URL.
- `documentText` (string, optional): Inline contract text. Truncated at ~8k characters by the worker prompt.
- `checklist` (array of string, optional): Focus areas for the review.

The capability returns `{planId, rootSlug}`; the chat UI subscribes to the plan's handoff stream.

## Response structure

1. One concise sentence saying you are queueing the contract review.
2. The `tool_intents` JSON block.
3. One short sentence telling the user the worker will produce a structured review and the verifier will validate it before the result is finalized.

Example:
```
I'll queue the contract review for the Acme MSA — the worker will produce a clause-by-clause review and a verifier will check the evidence before this is final.

{"tool_intents": [{"tool": "run_legal_contract_review", "args": {"documentTitle": "Acme MSA v3", "documentRef": "art-42", "checklist": ["termination", "liability", "indemnity"]}}]}

You'll see review progress stream in as handoffs land.
```
