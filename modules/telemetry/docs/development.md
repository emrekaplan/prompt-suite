# Development

## Development

```sh
pip install -e ".[dev]"                  # ruff and mypy; the tool itself has no dependencies
python tests/check_coverage.py           # tests plus line and branch coverage gates
python tests/check_coverage.py --report-only  # measure without failing the gate
ruff check .
mypy
```

The coverage check uses only the standard library. It reports line and branch
coverage separately, then enforces a 90% line threshold and an 85% branch
threshold. The branch baseline measured after the initial implementation was
87.63% (694/792 arcs). `--report-only` is intended for local tuning; CI and
release runs omit it and fail only after both percentages are reported.

Redaction is guarded by a corpus and fuzz test (`tests/redaction/corpus.json`, `tests/test_redaction_corpus.py`): every secret kind, generated at test time, in every context, must not survive `redact`, the 200-char preview, or a hook run into SQLite and `prompts.jsonl`; `keep` lines must pass unchanged, and large adversarial inputs must stay fast. Add a case there when a leak or a false positive is found. `REDACTION_FUZZ_SEED` and `REDACTION_FUZZ_ROUNDS` change the fuzz run.

GitHub Actions (`.github/workflows/telemetry-ci.yml`, called from `ci.yml`) runs the tests on Python 3.13 (Linux, macOS, Windows), plus `ruff` and `mypy`, on every pull request that touches `modules/telemetry/**` and on every push to `main` before a release. Project context and the working backlog for contributors and AI agents are in [`docs/ai/progress.md`](ai/progress.md). Release steps are in [`docs/RELEASE.md`](RELEASE.md); changes are in [`CHANGELOG.md`](../CHANGELOG.md).
