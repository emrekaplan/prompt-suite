# PromptSuite: repository conventions

- Every tool lives in its own folder under `tools/` (today: `tools/router/`, `tools/telemetry/`, `tools/compact/`, `tools/library/`, `tools/shield/`, `tools/estimate/`, `tools/suite/`). Put any new tool in `tools/<name>/`, never at the repository root.
- Each tool has its own `README.md`, `CHANGELOG.md`, tests and docs; Python tools share `.github/workflows/python-tool-ci.yml` (called by `ci.yml` for `tools/<name>/**`).
- One suite version in `VERSION`; tool package versions match it. Release notes: root `CHANGELOG.md` plus each tool's section.
- Releases are automatic on merge to `main` after `validate` passes. Use Conventional Commits (`feat:`, `fix:`, `feat!:`) so the version bump is right.
