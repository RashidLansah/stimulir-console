# Root Cause Analysis

- Trace the execution path that explains the bug or behavior.
- Identify the exact file, symbol, branch, or state transition that causes the issue.
- Distinguish confirmed evidence from inference.
- Prefer one targeted search followed by concrete file reads over repeated broad repository scans.
- Avoid generated, vendor, cache, and coverage paths unless the evidence explicitly points there.
- End with the smallest credible fix or next inspection step.
