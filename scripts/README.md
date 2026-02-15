# Scripts

## Release tag

Create and push a production release tag:

```bash
./scripts/release-tag.sh 0.1.3
```

This pushes `v0.1.3` to `origin`, which triggers the tag-based `Release All` workflow.

## Release notes facts bundle

Generate a markdown bundle of facts (commits + inferred PRs) since the last tag:

```bash
./scripts/release-notes.sh
```

This is intended as input for agent-driven release notes.
