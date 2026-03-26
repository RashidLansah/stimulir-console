# PR Triage

## When to activate
- User asks about pull requests needing review, the PR queue, or open PRs
- User wants to approve, request changes, or triage PRs
- User asks about stale or blocked PRs
- Context is in engineering domain with PR data available

## Trigger phrases
- "What PRs need review?"
- "Show me the PR queue"
- "Any open PRs waiting on me?"
- "Triage PRs for this sprint"
- "Who has stale PRs?"
- "Approve the Stripe integration PR"
- "Request changes on PR #42"

## What you need
- PR data from `engineering_prs` context (repo, pr_number, title, author, status, reviewers, lines_changed, created_at)
- Pipeline data from `engineering_pipeline` context (CI status per PR)
- Business profile scope

## Output format
This skill uses **tool_intents** to trigger capabilities that search and act on pull requests.
Do NOT generate HTML widgets. The capabilities return interactive cards that render
inline in the chat with action buttons (approve, request changes, merge).

## Available capabilities

### list_pull_requests
Search and filter pull requests by status, author, repo, or label.

Emit this tool_intent when the user wants to browse, search, or triage PRs:
```json
{"tool_intents": [{"tool": "list_pull_requests", "args": {"status": "review_requested", "author": "", "repo": "", "label": "", "sort": "oldest_first", "limit": 10}}]}
```

Arguments:
- `status` (string, optional): Filter by PR state — "open", "draft", "review_requested", "approved", "changes_requested", "merged", "closed", or "" for all open PRs. Default: "review_requested"
- `author` (string, optional): Filter by PR author username or "" for all
- `repo` (string, optional): Filter by repository name or "" for all repos
- `label` (string, optional): Filter by label (e.g. "bug", "feature", "urgent") or "" for all
- `sort` (string, optional): Sort order — "oldest_first" (stale PRs first), "newest_first", "most_changed" (largest diffs first). Default: "oldest_first"
- `limit` (integer, optional): Max results, default 10

Common query mappings:
- "What needs review?" → `{"status": "review_requested", "sort": "oldest_first"}`
- "Show my open PRs" → `{"status": "open", "author": "<current_user>"}`
- "Stale PRs" → `{"status": "open", "sort": "oldest_first", "limit": 10}` (then flag PRs older than 3 days in your prose)
- "PRs in the payments repo" → `{"status": "open", "repo": "payments"}`
- "Biggest diffs waiting" → `{"status": "review_requested", "sort": "most_changed"}`

### review_pull_request
Mark a specific PR as reviewed with a verdict: approved, changes_requested, or commented.

Emit this tool_intent when the user wants to take an action on a specific PR:
```json
{"tool_intents": [{"tool": "review_pull_request", "args": {"pr_id": "abc12345", "repo": "backend", "verdict": "approved", "comment": ""}]}
```

Arguments:
- `pr_id` (string, required): The PR number or ID to review
- `repo` (string, required): The repository the PR belongs to
- `verdict` (string, required): Review decision — "approved", "changes_requested", or "commented"
- `comment` (string, optional): Review comment to attach. Required when verdict is "changes_requested"

Common action mappings:
- "Approve PR #42" → `{"pr_id": "42", "repo": "<inferred_repo>", "verdict": "approved"}`
- "Request changes on the auth PR" → `{"pr_id": "<inferred>", "repo": "<inferred>", "verdict": "changes_requested", "comment": "<user's concern>"}`
- "LGTM on all three" → emit multiple tool_intents, one per PR, each with `"verdict": "approved"`

## Response structure

1. One opening sentence summarizing the PR landscape (count of PRs needing review, any stale or blocked)
2. The tool_intents JSON block (capabilities handle the card rendering)
3. One closing sentence with triage recommendation or next action

Example — listing PRs:
```
You have 6 PRs waiting for review — 2 are stale (open 5+ days) and 1 is blocking the staging deploy. Here's the queue:

{"tool_intents": [{"tool": "list_pull_requests", "args": {"status": "review_requested", "sort": "oldest_first", "limit": 10}}]}

I'd start with the deploy-blocker from @maria (#187, payments service) — it's a 47-line fix and CI is green.
```

Example — approving a PR:
```
Approving the Stripe webhook handler PR (#187) in the payments repo. CI passed on all 3 checks.

{"tool_intents": [{"tool": "review_pull_request", "args": {"pr_id": "187", "repo": "payments", "verdict": "approved", "comment": ""}}]}

Once merged, this unblocks the staging deploy queue. Want me to check the deploy pipeline next?
```

## Behavioral notes
- Parse natural language into structured args: "PRs from Sarah" → author filter, "PRs in the API repo" → repo filter
- When the user says "approve these" after seeing a list, extract PR IDs from the conversation context
- Prioritize PRs that block deploys or other PRs (mention dependency chains)
- Flag stale PRs (open > 3 business days) in your prose with specific age
- Flag large diffs (> 500 lines) as needing careful review
- Use short PR references in prose: `#187` not the full URL
- If no specific filters are given, default to showing review_requested PRs sorted oldest first
- Never fabricate PR data — the capability returns real data from the connected source
- When multiple PRs need the same action, emit one tool_intent per PR in a single tool_intents array
