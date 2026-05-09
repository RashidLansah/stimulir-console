# Contract Review

## When to activate
- User asks to review, analyze, redline, or summarize a legal contract or agreement.
- User pastes contract text or attaches a contract document and asks for a review.
- User asks about specific clauses (termination, liability cap, indemnity, IP assignment, governing law, auto-renewal, MFN, exclusivity, non-compete, etc.).
- User asks "what's risky in this contract" or "find the gotchas in this agreement".

## Output format
Inline structured review. The skill emits a Markdown report directly in chat with the sections below. Future wiring will dispatch to the legal choreo worker `legal_contract_review` so the same review can run against long documents without filling chat context, but for now the LLM produces the analysis inline.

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

## Future tool shape (capability pending choreo_orchestrate wiring)
When the choreo layer is wired, this skill will emit:
```json
{"tool_intents": [{"tool": "run_legal_contract_review", "args": {
  "documentRef": "<artifact id or URL>",
  "checklist": ["termination", "liability", "indemnity", "ip", "governing_law"],
  "playbookRef": "<optional playbook id>"
}}]}
```
The worker will return a structured review artifact + acceptance evidence the verifier can read.
