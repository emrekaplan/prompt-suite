# PromptSuite: repository conventions

- Every tool lives in its own folder under `tools/` (today: `tools/router/`, `tools/telemetry/`, `tools/compact/`, `tools/library/`, `tools/shield/`, `tools/estimate/`, `tools/suite/`). Put any new tool in `tools/<name>/`, never at the repository root.
- `scripts/` holds the standalone installer (`install.py` + wrappers) and its tests; it is not a tool. No tool may define console scripts or ship executables: hooks and docs use `python -m prompt_<tool>` (guarded by `scripts/tests/test_managed_client.py`). Shared hook-launcher code is `tools/_shared/launcher.py`.
- Each tool has its own `README.md`, `CHANGELOG.md`, tests and docs; Python tools share `.github/workflows/python-tool-ci.yml` (called by `ci.yml` for `tools/<name>/**`).
- One suite version in `VERSION`; tool package versions match it. Release notes: root `CHANGELOG.md` plus each tool's section.
- Releases are automatic on merge to `main` after `validate` passes. Use Conventional Commits (`feat:`, `fix:`, `feat!:`) so the version bump is right.
