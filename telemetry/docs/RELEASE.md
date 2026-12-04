# Releasing Prompt Telemetry

1. Bump `__version__` in `prompt_telemetry/__init__.py` (the package version is read from it).
2. Add a `## [<version>] - <date>` section to `CHANGELOG.md`.
3. Check that CI is green on the release commit (`Telemetry CI`).
4. Merge to `main`, then release the suite: bump the root `VERSION`, add a section to the root `CHANGELOG.md`, merge, and tag that merge commit:

   ```sh
   git tag v<suite-version> <merge-commit>
   git push origin v<suite-version>
   ```

The `Release Prompt Suite` workflow then:

- fails if the tag differs from `VERSION`, or a changelog (suite, router or telemetry) has no section for its current version;
- runs the router and telemetry tests, with the coverage gate;
- builds the telemetry sdist and wheel and the router archives, and publishes them on one GitHub Release titled "Prompt Suite <version>". The notes are the suite section followed by each tool's section.

Nothing is published to PyPI.
