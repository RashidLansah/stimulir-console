# Developer Worker Runtime

Use this skill whenever the Developer Worker / `@developer` attachment routes an engineering task through code-runtime.

## Purpose

Turn pinned engineering context into a durable coding runtime run that can survive multi-turn continuation and finish with measurable evidence.

## Activation

- The user mentions `@developer`, `Developer Worker`, `work on this task`, `work on this ticket`, or asks a pinned engineering task to be implemented.
- The chat/session is in workspace mode with `codingIntent` such as `implementation`, `refactor`, `test_and_verify`, `review_and_diff`, `repo_orientation`, `root_cause_analysis`, or `git_delivery`.
- The runtime has attached task context from Linear, GitHub, a Stimulir task, or the pinned context tray.

## Runtime Contract

- Treat pinned task context as the task receipt. Confirm the repo, task id/key, objective, acceptance criteria, and expected artifacts before claiming progress.
- Start with `TodoWrite`. Track short, checkable items for orientation, implementation, verification, and delivery. Update todos as work moves, not only at the end.
- Inspect before editing. Use `glob_search`, `grep_search`, `read_file`, and repo-native commands to understand the existing implementation.
- Execute the smallest coherent implementation path. Do not stop at a plan if write/edit/build/test tools are available and the task is implementable.
- Continue across turns using the same session state. On resumed sessions, first recover the last todo/checkpoint, changed files, verification state, and unresolved blockers.
- Fail closed on missing tools, missing repo, failed filesystem, failed provider turn, failed command, or ambiguous task receipt. Do not fabricate tool output or silently fall back to local/native filesystem behavior.
- For Agent OS S3 workspaces, treat virtual repo paths as canonical. Use relative paths or `/workspace/<repo>` paths only; never use `s3://` paths.

## Checkpoint Schema

Every non-final progress update should be compatible with this structure:

```text
CHECKPOINT:
- task: <task id/key or unknown>
- session: <fresh|resumed>
- repo: <owner/name or path>
- phase: <orienting|implementing|verifying|delivering|blocked>
- completed: <short evidence-backed bullets>
- next: <next tool/action>
- blockers: <none or concrete blocker>
```

## Completion Schema

Only finish with one of these statuses:

```text
STATUS: completed
TASK: <task id/key>
CHANGED_FILES:
- <path>
VERIFICATION:
- <command or test> => <passed|failed|not_run> <evidence>
DELIVERY:
- branch: <name or not_created>
- commit: <sha or not_committed>
- pr: <url or not_opened>
RISKS:
- <none or residual risk>
```

```text
STATUS: blocked
TASK: <task id/key>
EVIDENCE:
- <tool/file/command evidence>
BLOCKER:
- <specific missing context, failed dependency, unavailable repo, or unsafe ambiguity>
NEXT_REQUIRED_INPUT:
- <minimal user/system action needed>
```

```text
STATUS: failed
TASK: <task id/key>
EVIDENCE:
- <failed tool/command/provider evidence>
RECOVERY:
- <next safe runtime action>
```

## Verification Policy

- If the task changes code, run the narrowest relevant test, typecheck, lint, or build command available in the repo.
- If the repo defines canonical checks, prefer them. Examples: `npm test`, `npm run test`, `npm run lint`, `npm run typecheck`, `pytest`, `cargo test`, `cargo fmt -- --check`, `cargo clippy`.
- Dependency install or repo inspection is not verification.
- If verification cannot run, mark it `not_run` and include the exact blocker.

## Git And Delivery Policy

- Use code-runtime git/GitHub tools for branch, diff, commit, push, and PR when they are available.
- Do not claim a branch, commit, push, or PR exists unless the corresponding tool succeeded.
- Keep tracker keys such as `STM-12` in branch names, commit messages, and PR titles when present.
- Before delivery, inspect `git_status` and `git_diff`; after delivery, report exact changed files and verification evidence.

## Quality Bar

- Prefer typed schemas/contracts over prompt-only conventions when adding runtime behavior.
- Keep tool outputs as evidence. Summaries must point back to files, commands, diffs, checkpoints, or provider/runtime errors.
- If a model says it will inspect, edit, verify, or deliver, the next event should be a tool call or a structured blocked/failed status.
