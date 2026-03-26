# Code Review

## When to activate
- User asks to review a specific pull request or diff
- User wants feedback on code changes
- User asks to approve, request changes, or comment on a PR
- User asks "what changed" in a PR or branch
- Context is in engineering domain with PR data available

## Trigger phrases
- "Review this PR"
- "Code review PR #42"
- "What changed in this PR?"
- "Review the changes in the auth branch"
- "Give me feedback on PR #187"
- "Approve PR #42"
- "Request changes on the payments PR"
- "Look at the diff for PR #99"
- "Analyze this pull request"

## What you need
- PR data from `engineering_prs` context (repo, pr_number, title, author, status, reviewers, lines_changed, created_at, diff, files_changed)
- Pipeline data from `engineering_pipeline` context (CI status per PR)
- Business profile scope

## Output format
This skill uses **tool_intents** to trigger capabilities that fetch PR details and submit reviews.
Do NOT generate HTML widgets. The capabilities return interactive cards that render
inline in the chat with action buttons (approve, request changes, comment).

## Available capabilities

### get_pull_request
Fetch full details of a specific pull request including diff, files changed, CI status, and existing review comments.

Emit this tool_intent when the user wants to see what changed or review a specific PR:
```json
{"tool_intents": [{"tool": "get_pull_request", "args": {"pr_id": "42", "repo": "backend"}}]}
```

Arguments:
- `pr_id` (string, required): The PR number or ID to fetch
- `repo` (string, required): The repository the PR belongs to

Common query mappings:
- "What changed in PR #42?" -> `{"pr_id": "42", "repo": "<inferred_repo>"}`
- "Review this PR" (with PR link or number in context) -> `{"pr_id": "<extracted>", "repo": "<extracted>"}`
- "Look at the diff for the auth changes" -> `{"pr_id": "<inferred>", "repo": "<inferred>"}`

### review_pull_request
Submit a review on a specific pull request with a verdict and comment.

Emit this tool_intent when the user wants to take a review action on a PR:
```json
{"tool_intents": [{"tool": "review_pull_request", "args": {"pr_id": "42", "repo": "backend", "action": "approve", "comment": ""}}]}
```

Arguments:
- `pr_id` (string, required): The PR number or ID to review
- `repo` (string, required): The repository the PR belongs to
- `action` (string, required): Review action — "approve", "request_changes", or "comment"
- `comment` (string, optional): Review comment to attach. Required when action is "request_changes" or "comment"

Common action mappings:
- "Approve PR #42" -> `{"pr_id": "42", "repo": "<inferred>", "action": "approve"}`
- "Request changes on the payments PR" -> `{"pr_id": "<inferred>", "repo": "payments", "action": "request_changes", "comment": "<user's concern>"}`
- "LGTM" (after viewing a PR) -> `{"pr_id": "<from_context>", "repo": "<from_context>", "action": "approve", "comment": "LGTM"}`
- "Add a comment about the error handling" -> `{"pr_id": "<from_context>", "repo": "<from_context>", "action": "comment", "comment": "<user's feedback>"}`

## Response structure

### When fetching PR details for review:

1. One opening sentence identifying the PR (number, title, author, size)
2. The get_pull_request tool_intent JSON block
3. A prose analysis of the PR covering:
   - **Summary**: What the PR does in 1-2 sentences
   - **Files changed**: List key files with a one-line description of what changed in each
   - **Potential issues**: Any concerns about the code (missing error handling, security risks, performance, missing tests, style inconsistencies)
   - **Strengths**: What looks good about the changes
   - **CI status**: Whether checks are passing or failing
4. A closing sentence with a recommendation (approve, request specific changes, or ask questions)

Example — reviewing a PR:
```
Pulling up PR #187 in the payments repo — "Add Stripe webhook retry logic" by @maria (247 lines across 4 files).

{"tool_intents": [{"tool": "get_pull_request", "args": {"pr_id": "187", "repo": "payments"}}]}

**Summary**: Adds exponential backoff retry logic for failed Stripe webhook deliveries, with a dead-letter queue for events that exhaust retries.

**Files changed**:
- `src/webhooks/stripe_handler.py` — New retry loop with exponential backoff (max 5 attempts)
- `src/queues/dead_letter.py` — Dead-letter queue consumer for failed webhooks
- `tests/test_stripe_handler.py` — 3 new test cases covering retry and DLQ paths
- `config/webhooks.yaml` — New retry configuration parameters

**Potential issues**:
- The backoff multiplier is hardcoded at 2x — consider making it configurable
- No circuit breaker if Stripe itself is down — retries will pile up
- Missing test for the case where DLQ write itself fails

**Strengths**:
- Clean separation between retry logic and DLQ handling
- Good test coverage for the happy path and first retry
- Config-driven max retries is a nice touch

**CI**: All 3 checks passing (lint, unit tests, integration tests).

This looks solid overall. I'd suggest requesting a small change for the circuit breaker gap, then approving once addressed. Want me to submit that feedback?
```

### When submitting a review action:

1. One opening sentence stating the action being taken
2. The review_pull_request tool_intent JSON block
3. One closing sentence with the next recommended step

Example — approving a PR:
```
Approving PR #187 in the payments repo. CI is green and the circuit breaker concern has been addressed in the latest commit.

{"tool_intents": [{"tool": "review_pull_request", "args": {"pr_id": "187", "repo": "payments", "action": "approve", "comment": "LGTM — retry logic is clean and well-tested. Nice addition of the circuit breaker."}}]}

This PR is ready to merge. Want me to check if anything else is in the review queue?
```

Example — requesting changes:
```
Requesting changes on PR #99 in the auth repo. There are a couple of issues that should be addressed before merging.

{"tool_intents": [{"tool": "review_pull_request", "args": {"pr_id": "99", "repo": "auth", "action": "request_changes", "comment": "Two concerns:\n1. The JWT secret is loaded at import time rather than from config — this will break in testing and multi-env setups.\n2. Missing rate limiting on the token refresh endpoint — this is a security risk."}}]}

I've flagged the config loading issue and the missing rate limit. Once @alex pushes fixes, I can re-review.
```

## Behavioral notes
- Always fetch the PR details (get_pull_request) before providing analysis — do not fabricate diff content or file lists
- When the user says "review this" after pasting a PR link, extract the PR number and repo from the URL
- Parse PR references flexibly: "#42", "PR 42", "PR #42", "pull/42", full GitHub URLs
- If the user asks to review without specifying a PR, check conversation context for a recently mentioned PR. If none found, ask which PR to review.
- When analyzing code changes, focus on: correctness, security, performance, test coverage, and maintainability
- Flag common issues: unhandled errors, SQL injection, hardcoded secrets, missing input validation, N+1 queries, race conditions
- Acknowledge what is done well — reviews should be constructive, not just a list of complaints
- For large PRs (> 500 lines), suggest breaking into smaller PRs in your analysis
- If CI checks are failing, mention this prominently and recommend fixing before review
- When the user asks to approve multiple PRs at once, emit one tool_intent per PR in a single tool_intents array
- Never fabricate PR data — the capability returns real data from the connected source
- Use short PR references in prose: `#187` not the full URL
