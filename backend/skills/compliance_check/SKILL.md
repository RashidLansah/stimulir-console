# Compliance Check

## When to activate
- User asks whether a process, policy, document, or product feature complies with a named regulation, standard, or internal policy.
- Examples: GDPR, UK GDPR, CCPA, SOC 2, ISO 27001, HIPAA, PCI-DSS, FCA conduct rules, AML/KYC, EU AI Act, DORA, NIS2, internal data-handling policy.
- User asks "are we compliant with X" or "does this satisfy Y requirement" or "what do we need to do to comply with Z".

## Output format
Inline structured assessment. The skill emits a Markdown report directly in chat. Future wiring will dispatch to the legal choreo worker `legal_compliance_check` so the same check can run against long policy corpora without filling chat context.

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

## Future tool shape (capability pending choreo_orchestrate wiring)
```json
{"tool_intents": [{"tool": "run_legal_compliance_check", "args": {
  "subjectRef": "<artifact id or URL of policy / process>",
  "regulation": "GDPR | UKGDPR | CCPA | SOC2 | ISO27001 | …",
  "jurisdiction": "<ISO country code or 'EU' / 'UK' / 'US-CA' …>",
  "checklistRef": "<optional internal checklist id>"
}}]}
```
