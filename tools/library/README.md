# PromptSuite Library

Plain-file Markdown prompt template library (`project` > `user` > `builtin`) with declarative variable rendering (`{{var}}`, `{{var|default}}`, `{{#if var}}`), CI linting, offline `.tar.gz` sharing, and native sync to **Claude Code** skills and **GitHub Copilot** prompts. Python 3.13+, stdlib-only, runs offline on Linux, macOS, and Windows.

## Usage

### Basics

```sh
python -m promptsuite_library list [--tag review]                            # list templates (includes 8 built-ins)
python -m promptsuite_library search "root cause" && python -m promptsuite_library show code-review
git diff | python -m promptsuite_library render code-review --var focus="races" --clip
python -m promptsuite_library new my-check --scope project --tags review     # scaffold .promptsuite-library/my-check.md (also: fork, delete)
python -m promptsuite_library lint --strict --max-tokens 400                 # validate frontmatter, vars, and token budget
python -m promptsuite_library export team.tar.gz && python -m promptsuite_library import team.tar.gz --scope project
python -m promptsuite_library status [--json]                                # locations, counts, sync info
python -m promptsuite_library doctor [--json]                                # verify templates, lint, and synced files
```

### On / Off

Host sync is explicit (`sync` is dry-run unless `--apply` is passed) and tags generated files with `<!-- managed-by: promptsuite-library ... -->` so hand-authored files are never touched.

```sh
python -m promptsuite_library sync --apply                     # enable/update Claude skills & Copilot prompts (user scope)
python -m promptsuite_library sync --apply --target project    # sync into .claude/skills/ and .github/prompts/
python -m promptsuite_library sync --apply --prune             # also remove stale managed files
python -m promptsuite_library unsync                           # remove all managed host files (keeps your templates)
```

### Configuration

Templates resolve from `.promptsuite-library/*.md` (project), `~/.local/share/promptsuite-library/templates/*.md` (user; `%LOCALAPPDATA%\promptsuite-library\templates` on Windows), then built-ins.

```sh
python -m promptsuite_library config show
python -m promptsuite_library config prefix ""                 # customize sync name prefix (default: "pl-")
python -m promptsuite_library config builtins off              # exclude built-ins from default sync (on | off)
```

## Install, update, and uninstall

### Install

Easiest: `python scripts/install.py` (asks yes/no, installs every tool one by one; uv optional). No `.exe` launcher is created: hooks and commands run `python -m promptsuite_library`, so they also work inside the Copilot CLI sandbox ([details](../shield/README.md#copilot-cli-sandbox-hook-failed-0x80070002)). By hand:

```sh
python -m pip install ./promptsuite_library-<version>-py3-none-any.whl
python -m promptsuite_library list
python -m promptsuite_library sync --apply && python -m promptsuite_library doctor
```

### Update

```sh
python -m pip install --force-reinstall ./promptsuite_library-<version>-py3-none-any.whl
python -m promptsuite_library sync --apply --prune                                   # refresh synced skills/prompts
```

### Uninstall

Remove synced host files first, then uninstall the package:

```sh
python -m promptsuite_library uninstall                 # removes synced host files, keeps your templates
python -m promptsuite_library uninstall --purge         # also deletes user data folder (asks for DELETE; --yes skips)
python -m pip uninstall promptsuite-library
```

## Docs

[Template format & lint rules](docs/format.md) · [`CHANGELOG.md`](CHANGELOG.md)
