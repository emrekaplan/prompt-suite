# Releasing Prompt Telemetry

1. Bump the root `VERSION` and set `__version__` in `prompt_telemetry/__init__.py` and `version` in both router manifests to that value.
2. Add a `## [<suite-version>] - <date>` section to the suite, router and telemetry changelogs.
3. Check that CI is green on the release commit (`Telemetry CI`).
4. Merge to `main`, then tag that merge commit:

   ```sh
   git tag v<suite-version> <merge-commit>
   git push origin v<suite-version>
   ```

The `Release Prompt Suite` workflow then:

- fails if the tag differs from `VERSION`, either tool version differs from it, or a changelog (suite, router or telemetry) has no section for that version;
- runs the router and telemetry tests, with the coverage gate;
- builds the telemetry sdist and wheel and the router archives, then publishes them on one GitHub Release titled "Prompt Suite <version>". The `prompt-suite-<version>.zip` contains both router host packages and the telemetry wheel and sdist. The notes are the suite section followed by each tool's section.

Nothing is published to PyPI.
