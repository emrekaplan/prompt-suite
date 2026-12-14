# Prompt Library

Plain-file Markdown prompt template library (`project` > `user` > `builtin`) with declarative variable rendering (`{{var}}`, `{{var|default}}`, `{{#if var}}`), CI linting, offline `.tar.gz` sharing, and native sync to **Claude Code** skills and **GitHub Copilot** prompts. Python 3.13+, stdlib-only, runs offline on Linux, macOS, and Windows.

## Usage

### Basics

```sh
prompt-library list [--tag review]                            # list templates (includes 8 built-ins)
prompt-library search "root cause" && prompt-library show code-review
git diff | prompt-library render code-review --var focus="races" --clip
prompt-library new my-check --scope project --tags review     # scaffold .prompt-library/my-check.md (also: fork, delete)
prompt-library lint --strict --max-tokens 400                 # validate frontmatter, vars, and token budget
prompt-library export team.tar.gz && prompt-library import team.tar.gz --scope project
prompt-library status [--json]                                # locations, counts, sync info
prompt-library doctor                                         # verify templates, lint, and synced files
```

### On / Off

Host sync is explicit (`sync` is dry-run unless `--apply` is passed) and tags generated files with `<!-- managed-by: prompt-library ... -->` so hand-authored files are never touched.

```sh
prompt-library sync --apply                     # enable/update Claude skills & Copilot prompts (user scope)
prompt-library sync --apply --target project    # sync into .claude/skills/ and .github/prompts/
prompt-library sync --apply --prune             # also remove stale managed files
prompt-library unsync                           # remove all managed host files (keeps your templates)
```

### Configuration

Templates resolve from `.prompt-library/*.md` (project), `~/.local/share/prompt-library/templates/*.md` (user; `%LOCALAPPDATA%\prompt-library\templates` on Windows), then built-ins.

```sh
prompt-library config show
prompt-library config prefix ""                 # customize sync name prefix (default: "pl-")
prompt-library config builtins off              # exclude built-ins from default sync (on | off)
```

## Install, update, and uninstall

### Install

```sh
uv tool install ./prompt_library-<version>-py3-none-any.whl   # or: uv tool install ./tools/library (pip also works)
prompt-library list
prompt-library sync --apply && prompt-library doctor
```

### Update

```sh
uv tool install --force ./prompt_library-<version>-py3-none-any.whl   # or: pip install --force-reinstall ...
prompt-library sync --apply --prune                                   # refresh synced skills/prompts
```

### Uninstall

Remove synced host files first, then uninstall the package:

```sh
prompt-library uninstall                 # removes synced host files, keeps your templates
prompt-library uninstall --purge         # also deletes user data folder (asks for DELETE; --yes skips)
uv tool uninstall prompt-library         # or: pip uninstall prompt-library
```

## Docs

[Template format & lint rules](docs/format.md) · [`CHANGELOG.md`](CHANGELOG.md)
