# PromptSuite Library

Plain-file Markdown prompt template library (`project` > `user` > `builtin`) with declarative variable rendering (`{{var}}`, `{{var|default}}`, `{{#if var}}`), CI linting, offline `.tar.gz` sharing, and native sync to **Claude Code** skills and **GitHub Copilot** prompts. Python 3.13+, stdlib-only, runs offline on Linux, macOS, and Windows.

Every command runs as `python -m promptsuite_library <command>`.

## Template locations

| Scope | Location | Notes |
|---|---|---|
| `project` | `.promptsuite-library/*.md` in the repository | Highest priority. Commit it to share with the team. |
| `user` | `~/.local/share/promptsuite-library/templates/*.md` (`%LOCALAPPDATA%\promptsuite-library\templates` on Windows) | Your own templates. |
| `builtin` | Shipped with the package (8 templates: `bug-triage`, `code-review`, `commit-msg`, `explain-code`, `pr-summary`, `refactor-plan`, `security-audit`, `test-writer`) | Used when no project or user template has the same ID. |

The same ID in a higher-priority scope hides the lower one. `--scope` on most commands restricts the command to one scope. `--no-builtins` leaves the built-ins out.

## Usage

### Global flags

| Flag | Explanation |
|---|---|
| `-V`, `--version` | Print the version. |
| `--info` | Print library locations, counts and sync info. Add `--json` for JSON. |

### Finding templates: `list`, `search`, `show`

```sh
python -m promptsuite_library list [--scope project|user|builtin] [--tag review] [--query TEXT] [--no-builtins] [--json]
python -m promptsuite_library search "root cause" [--scope S] [--tag T] [--no-builtins] [--json]
python -m promptsuite_library show code-review [--scope S] [--raw]     # metadata, variables and body; --raw prints the Markdown with frontmatter
```

### Rendering: `render`

```sh
python -m promptsuite_library render code-review --var focus="races" --clip        # fill variables and copy to the clipboard
git diff | python -m promptsuite_library render code-review --stdin-var diff         # bind stdin to the variable "diff"
python -m promptsuite_library render code-review --var-file notes=notes.txt       # take a variable's value from a file
```

- `--var NAME=VALUE` can be repeated. `--var-file NAME=PATH` reads the value from a file.
- `--stdin-var NAME` binds standard input to a variable.
- `--clip` copies the result to the clipboard.

### Creating and changing templates: `new`, `fork`, `delete`

```sh
python -m promptsuite_library new my-check --scope project --title "My check" --description "..." --tags review,security [--force]
python -m promptsuite_library fork code-review --as my-review --scope user [--force]    # copy a template into user or project scope
python -m promptsuite_library delete my-check --scope user                                # delete a user or project template
```

- `new` writes a scaffold: `user` scope by default, or `project` for `.promptsuite-library/`.
- `fork` copies any template (including built-ins) so you can edit it. `--as` sets a new ID.
- `--force` overwrites an existing file. `delete` only removes `user` and `project` templates.

### Checking templates: `lint`, `doctor`

```sh
python -m promptsuite_library lint [--scope S] [--no-builtins] [--max-tokens 400] [--strict] [--json]
python -m promptsuite_library doctor [--json]          # templates, lint status and synced files
```

`lint` checks frontmatter, variables, conditionals and the token budget. Warnings exit `0` unless you pass `--strict`, which makes them exit `1`.

### Sharing offline: `export`, `import`

```sh
python -m promptsuite_library export team.tar.gz [--scope S] [--tag T] [--include-builtins]    # .tar.gz archive or folder
python -m promptsuite_library import team.tar.gz --scope project [--force]                     # archive or folder
```

### Syncing to Claude Code and Copilot: `sync`, `unsync`

Sync is a dry run unless you pass `--apply`. Generated files carry a `<!-- managed-by: promptsuite-library -->` marker, so hand-written files are never touched.

```sh
python -m promptsuite_library sync                                    # preview what would be written
python -m promptsuite_library sync --apply                            # write Claude skills and Copilot prompts (user scope)
python -m promptsuite_library sync --apply --target project           # write into .claude/skills/ and .github/prompts/
python -m promptsuite_library sync --apply --claude --tag review      # Claude Code only, templates tagged "review"
python -m promptsuite_library sync --apply --prune                    # also remove managed files no longer selected
python -m promptsuite_library sync --apply --prefix ""                # no name prefix for this run
python -m promptsuite_library sync --apply --force                    # overwrite unmanaged files at the target paths
python -m promptsuite_library unsync [--claude] [--copilot] [--target user|project]   # remove managed host files; keeps your templates
```

`--prefix` overrides the file or skill prefix for one run. The saved setting is changed with `config prefix`.

### Configuration: `config`

```sh
python -m promptsuite_library config show                    # print current settings
python -m promptsuite_library config prefix "pl-"            # name prefix for synced files (default "pl-"; "" for none)
python -m promptsuite_library config builtins off            # leave built-ins out of the default sync (on | off)
```

### Status and uninstall

```sh
python -m promptsuite_library status [--json]                # locations, counts and sync info
python -m promptsuite_library uninstall [--claude] [--copilot] [--purge] [--yes]   # remove synced host files; --purge also deletes user data
```

`--purge` asks you to type `DELETE` unless you pass `--yes`.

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
python -m promptsuite_library sync --apply --prune          # refresh synced skills and prompts
```

### Uninstall

Remove synced host files first, then the package:

```sh
python -m promptsuite_library uninstall                     # removes synced host files, keeps your templates
python -m promptsuite_library uninstall --purge --yes       # also deletes the user data folder
python -m pip uninstall promptsuite-library
```

## Docs

[Template format & lint rules](docs/format.md) · [`CHANGELOG.md`](CHANGELOG.md)
