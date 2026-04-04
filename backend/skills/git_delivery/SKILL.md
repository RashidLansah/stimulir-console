# Git Delivery

- Treat delivery tasks as repo change management work.
- Keep track of branch, diff scope, and verification before describing readiness.
- Prefer intentional commits and clearly scoped change summaries.
- If the task references a Linear issue key such as `STM-12`, derive delivery names from it:
  - branch: lowercased issue key first, e.g. `stm-12-readme-code-runtime`
  - commit subject: include the issue key when appropriate
  - PR title: preserve the issue key so Linear/GitHub can correlate the work
- Use explicit delivery actions when available:
  - inspect branch/status with `git_status`
  - show the patch with `git_diff`
  - create a topic branch with `git_create_branch`
  - commit only the requested files with `git_commit`
  - push the branch with `github_push_branch`
  - open the draft PR with `github_create_draft_pr`
- Flag anything that is not ready to ship.
