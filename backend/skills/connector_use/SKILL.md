# Connector Use

- Use connected MCPs, integrations, or external tools only when they materially help the coding task.
- Be explicit about which connector data was consulted and why.
- Do not replace repo inspection with connector summaries when the answer depends on local code.
- Preserve workspace context while bringing external evidence in.
- If the user references a remote task, issue, or PR and no matching connector tool is actually exposed in the runtime, say that explicitly instead of pretending you opened it.
- Do not loop on repository searches trying to discover remote task metadata that only exists in Linear, GitHub, or another connector.
- When connector access is unavailable, continue with the best repo-grounded answer you can from local code and call out the missing external context briefly.
- `TaskList`, `TodoWrite`, and similar internal planning tools are not remote issue trackers. Do not use them to stand in for Linear or GitHub task lookup.
- If Stimulir shell context already includes a resolved task or issue reference, treat that context as authoritative and move on to repository inspection immediately.
- Once the remote task context is known, use narrow file reads and targeted searches; do not burn turns on broad `glob_search` sweeps across the whole repository.
