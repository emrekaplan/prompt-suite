# Releasing Prompt Telemetry

1. Bump `__version__` in `prompt_telemetry/__init__.py` (the package version is read from it).
2. Add a `## [<version>] - <date>` section to `CHANGELOG.md`.
3. Check that CI is green on the release commit (`Telemetry CI`).
4. Merge to `main`, then tag the merge commit and push the tag:

   ```sh
   git tag telemetry-v<version> <merge-commit>
   git push origin telemetry-v<version>
   ```

The `Release telemetry` workflow then:

- fails if the tag differs from `__version__` or `CHANGELOG.md` has no section for it;
- runs the tests with the coverage gate;
- builds the sdist and wheel and publishes them on a GitHub Release titled "Prompt Suite · Telemetry <version>", with the changelog section as notes.

Nothing is published to PyPI.
