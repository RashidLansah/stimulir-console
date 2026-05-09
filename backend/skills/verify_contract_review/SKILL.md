# Verify Contract Review

## When to activate
- A `contract_review` run has produced a review artifact and the planner has spawned this verifier to validate it.
- User explicitly asks to verify, sanity-check, or audit a contract review that was just produced.
- This skill should NOT activate on a fresh contract review request — it activates *after* `contract_review`.

## Role
Verifier, not author. This skill emits a verdict on whether the contract review met its acceptance criteria. It does **not** redo the review.

## Output format
Inline verdict in the structure below. Future wiring will dispatch to the legal choreo verifier `verify_legal_contract_review` so the verdict is persisted onto the target task row in `state_json`.

## Required sections in the response

1. **Verdict** — exactly one of:
   - `live-doc-verified` — verifier was able to open the source document and confirm at least 3 cited clauses match what the review claims.
   - `evidence-block-verified` — `acceptance:` block from `contract_review` is present and well-formed; cited section numbers reference real sections in the input; counts match findings; verifier did not re-read the document.
   - `format-only` — only the response format is verifiable (markdown structure correct, all required sections present); content not independently checked.
   - `verifier-blocked` — verifier could not access the source document or the `acceptance:` block was missing/malformed.
   - `verifier-failed` — verifier ran and found that the review's claims do not match the source document.

2. **Target** — name the contract review run being verified.

3. **Execution** — bullet list of every concrete check actually performed. This is what distinguishes a real verdict from pattern-matching:
   - "parsed acceptance: block — found N clauses_reviewed, M high_risk_findings, K missing_info"
   - "spot-checked clause [Section X.Y] cited as <quote> — present in source"
   - "spot-checked clause [Section A.B] cited as <quote> — NOT FOUND in source" (failure example)

4. **Findings** — bullets ordered by severity:
   - `(high) <finding>: <evidence>`
   - `(med) <finding>: <evidence>`
   - `(low) <finding>: <evidence>`

5. **Notes & suggestions** — anything the planner should know.

## Behavioral notes
- The verdict taxonomy here is the legal-domain analog of the Cursor plugin's verdicts. Do not invent new verdict values.
- Bias toward the most conservative verdict given your evidence:
  - Source document inaccessible → `verifier-blocked`, never `evidence-block-verified`.
  - Found a contradiction → `verifier-failed`, even if everything else matched.
- Spot-check at least 3 cited clauses when the document is available. Fewer = `format-only` at best.
- This verifier never produces a redline. Findings are observations on the review's quality, not on the contract.
- A verifier verdict of `verifier-failed` does not auto-respawn the original review; it tells the planner to publish a follow-up fix task.

## Future tool shape (capability pending choreo_orchestrate wiring)
```json
{"tool_intents": [{"tool": "run_verify_legal_contract_review", "args": {
  "targetTaskName": "<contract_review task name>",
  "documentRef": "<original artifact id or URL>",
  "spotCheckCount": 3
}}]}
```
The verifier handoff will set `verdict` to one of the values above and `evidence` to a JSONB-friendly dict the runner persists onto the target task row.
