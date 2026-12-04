# Prompt Suite: repository conventions

- Every module lives in its own folder under `modules/` (today: `modules/router/`, `modules/telemetry/`). Put any new module in `modules/<name>/`, never at the repository root.
- Each module has its own `README.md`, `CHANGELOG.md`, tests and docs, and a CI workflow scoped to `modules/<name>/**` (see "Adding a module" in `README.md`).
- One suite version in `VERSION`; module package versions match it. Release notes: root `CHANGELOG.md` plus each module's section.
