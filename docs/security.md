# Security practices for PromptSuite

Scope: how this repository is protected, and how to run unreviewed code safely.

## What CI enforces (required)

The `security` job in `.github/workflows/ci.yml` must pass before `validate`:

| Check | Script | What it blocks |
|---|---|---|
| Workflow guard | `.github/scripts/check_workflows.py` | Actions not pinned to a full commit SHA, `pull_request_target`, workflows without `permissions:`, checkouts that keep credentials |
| Red-flag scan | `.github/scripts/redflag_scan.py` | `eval`/`exec`, `pickle`/`marshal` loading, `os.system`/`os.popen`, `shell=True`, `ctypes`, base64 blobs, URLs to unlisted hosts, literal credential paths (`~/.ssh`, `~/.aws`, `.netrc`, `.env`) |
| Guard tests | `.github/scripts/test_security_guards.py` | Regressions in both scripts above |

Every exception to the red-flag scan is an entry in `ALLOWLIST` in `redflag_scan.py`, with a reason. Adding one needs review.

## What CI reports (advisory)

- **bandit** (`-ll`) runs on `tools/`, `scripts/` and `templates/`. Current findings are mostly B608 (SQL built from constants) plus one B104 false positive (a string comparison). Advisory until reviewed.
- **pip-audit** checks the hash-locked CI tools in `.github/security/requirements-ci.txt`. PromptSuite runtime dependencies are none, so this covers CI tools only.

## Dependency policy

- Runtime: stdlib only, Python 3.10+. No third-party packages in shipped code.
- CI tooling: pinned in `.github/security/requirements-ci.in`, compiled with hashes into `requirements-ci.txt`, installed with `pip install --require-hashes`.
- New dependencies need an entry in `templates/ai-pr-gate/.ci/approved-dependencies.toml` and an approver who checks the publisher, age and downloads.
- Dependabot opens weekly update PRs for GitHub Actions and the CI requirements folder. A hash-locked file must be recompiled after each update.

## Running unreviewed code (isolation)

Run new or unreviewed tools and tests with no credentials and no home folder. Two ways:

### Option 1: Dev container (VS Code, Codespaces, or the `devcontainer` CLI)

`.devcontainer/devcontainer.json` starts a Python 3.13 container with the repository only. It does not mount your home folder and sets no secrets. Its post-create step runs the red-flag scan and the guard tests.

Strict isolation notes:
- The container keeps network access so that VS Code can install its server. For a network-off run, use Option 2.
- VS Code may forward your SSH agent and git config into the container. Turn those off in the Dev Containers settings if you need strict isolation.

### Option 2: Docker command (no extension needed)

```bash
docker run --rm -it --network none \
  -v "$PWD":/work:ro -w /work \
  python:3.13-slim \
  python3 -I .github/scripts/redflag_scan.py .
```

- `--network none`: no outbound network.
- `:ro`: the repository is read-only inside the container.
- No `-v ~:...`, no `--env-file`, no `--privileged`.

To run tests, copy the repository into a throwaway volume instead of mounting it read-write.

## Agent permissions

- Never run an agent with permission prompts skipped (for example `--dangerously-skip-permissions` or `bypassPermissions`) on a machine that holds real secrets.
- The `skip_permissions` setting (planned; see below) blocks or warns on these flags. Default: `block`.

## Tokens and accounts

- Use fine-grained GitHub tokens with minimum repository scope and short expiry (7 days suggested).
- Do not store long-lived tokens in the repository or in workflow secrets beyond what a job needs.
- Enable 2FA on every maintainer account.

## Release integrity

- Release archives come with build provenance (`actions/attest-build-provenance`) and a `SHA256SUMS` file. The installer checks the archive against `SHA256SUMS`.
- `gh attestation verify <archive> --repo lunaai-lab/prompt-suite` verifies provenance (requires GitHub CLI and access to the repository).

## Planned, not yet implemented

- `skip_permissions` check in `suite doctor` and a Shield rule (`block` default, `warn` optional).
- Semgrep with local rules only (no registry fetch).
- Branch ruleset: CODEOWNERS on `.github/workflows/`, `.github/scripts/`, `scripts/install*`, `tools/_shared/`, `.github/security/`. No approval count (solo flow).
