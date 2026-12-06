# Releasing Prompt Telemetry

Telemetry ships in the Prompt Suite release, which is automatic: every merge to
`main` that passes the `validate` job in `.github/workflows/ci.yml` is released.

1. Use [Conventional Commits](https://www.conventionalcommits.org/) in the pull
   request (squash title or commits): `feat:` → minor, `fix:` → patch, `feat!:`
   or a `BREAKING CHANGE:` footer → major. Without them the last digit is bumped.
2. Optional: to choose the version, bump the root `VERSION` above the last tag
   (and `__version__` in `prompt_telemetry/__init__.py` and the router manifests
   to match).
3. Optional: for hand-written notes, add a `## [<version>] - <date>` section to
   the suite, router and telemetry changelogs with the version that will be released.
4. Merge. CI validates (tests on 3.13 on Linux, macOS and Windows, coverage gate,
   ruff, mypy), then the release job:
   - stamps the version into `VERSION`, `__version__` and the router manifests (build tree only);
   - builds the telemetry sdist and wheel and the router archives, then publishes them on one GitHub Release titled "Prompt Suite <version>", tagged `v<version>` on the merge commit. The `prompt-suite-<version>.zip` contains both router host packages and the telemetry wheel and sdist. The notes are the changelog sections for that version, then the commits since the last release.

Nothing is published to PyPI.
