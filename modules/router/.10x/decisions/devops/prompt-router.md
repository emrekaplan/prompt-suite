# DevOps — prompt-router

- CI (updated for the merged layout): the repo is now `emrekaplan/prompt-suite` (formerly `prompt_router`); the router lives in `modules/router/`. `ci.yml` runs `router-validate.yml` (`claude plugin validate --strict`) for `modules/router/**` on PRs and for everything on `main`.
- Distribution: `/plugin marketplace add emrekaplan/prompt-suite`, then `/plugin install prompt-router@prompt-suite`; local `--plugin-dir modules/router`.
- Releases: automatic on merge to `main` after `validate` passes (`release.yml` tags `v<X.Y.Z>` and publishes the GitHub Release). Module CHANGELOGs and the root CHANGELOG are kept; no manual tag pushes.
- Original note (obsolete): no CHANGELOG or release tagging yet.
