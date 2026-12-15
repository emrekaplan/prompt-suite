# PromptSuite Shield

Deterministic local secret/PII leak blocker and tool-call guardrail for **Claude Code** and **GitHub Copilot CLI**. Zero LLM calls, zero raw secrets stored (append-only `0600` JSONL log with keyed HMAC-SHA256 fingerprints), Python 3.13+, stdlib-only, runs offline on Linux, macOS, and Windows.

## Usage

### Basics

```sh
python -m promptsuite_shield scan .                             # scan files/dirs offline (exits 1 on findings)
python -m promptsuite_shield scan --staged                      # scan git staged diff (pre-commit check)
python -m promptsuite_shield scan src/ --sarif > shield.sarif   # SARIF 2.1.0 output (also --json, stdin)
python -m promptsuite_shield redact leak.log -o clean.log       # deterministic typed IDs ([REDACTED:AWS_KEY:1])
python -m promptsuite_shield clip [--dry-run]                   # redact clipboard contents in-place
python -m promptsuite_shield stats --days 7 --by rule           # event summary (also: tail, prune --older-than 30 [--dry-run], doctor)
```

Active hooks guard outbound prompts (`UserPromptSubmit` blocks secrets/PII and saves a `0600` redacted copy) and tool calls (`PreToolUse` guards dangerous commands, sensitive paths, and secret writes using `ask` by default, never `allow`).

### On / Off

Prompt and tool-call hooks are **off** by default.

```sh
python -m promptsuite_shield on                                 # enable prompt and tool-call shielding
python -m promptsuite_shield off                                # disable shielding (env bypass: PROMPTSUITE_SHIELD=0)
python -m promptsuite_shield status                             # show enabled state, preset, surfaces, and hooks
python -m promptsuite_shield config surface tools off           # disable one surface only (prompts | tools)
```

### Configuration

User-only configuration lives in `~/.local/share/promptsuite-shield/config.json` (`%LOCALAPPDATA%\promptsuite-shield` on Windows); repo dotfiles are never auto-loaded.

```sh
python -m promptsuite_shield config show
python -m promptsuite_shield config preset safe|balanced|strict         # default: balanced
python -m promptsuite_shield config tool-action ask|deny                # default: ask (or per-rule: config rule-action <id> deny)
python -m promptsuite_shield config fail-closed on|off                  # default: off (fail-open)
python -m promptsuite_shield config copy on|off                         # auto-copy redacted prompt on block
python -m promptsuite_shield config category pii_extended on|off        # enable emails/phones/IPs on balanced preset
python -m promptsuite_shield config repo my-repo --preset safe
python -m promptsuite_shield rules add corp_token --pattern 'CORP_[A-Z0-9]{24}' --label CORP_TOKEN   # also: rules list|remove
python -m promptsuite_shield allow add --fingerprint <id>               # or: --repo my-repo --path 'tests/fixtures/**'
```

## Copilot CLI sandbox: hook failed (0x80070002)

**Symptom** (Windows, Copilot CLI with the sandbox on): every hook prints `Failed to start hook in the sandbox: backend_error ... CreateProcessSecurityEnvironment failed (HRESULT = 0x80070002)`, and asking Copilot to fix it ends with "I can't grant or bypass this hook permission. The sandbox policy must be updated for the hook at `...\.copilot\hooks\promptsuite_shield.json`".

**Cause.** With the sandbox enabled, [command hooks run inside it](https://docs.github.com/en/copilot/reference/hooks-reference) and the sandbox is [deny-by-default](https://docs.github.com/en/copilot/concepts/security-governance-and-network-settings/understanding-local-sandboxing): a path that is not granted cannot be used, and `PATH`/`env` in a hook grant nothing. Hooks written by earlier versions started a console-script launcher by bare name (`promptsuite-shield.exe` from the `uv tool` or `pip --user` Scripts folder). Windows error `0x80070002` is `ERROR_FILE_NOT_FOUND`: the sandbox could not resolve that launcher. This is our reading of the symptoms and the docs; the docs do not describe this exact error. The second message is Copilot refusing to widen the sandbox for itself: the policy has to be changed by you (or your admin), outside the session.

**Fix (this version).** Hooks no longer use a launcher. They run `<absolute path to python.exe> -m promptsuite_shield hook copilot <event>`. On Windows the Copilot entry uses the documented `powershell` field (`& 'C:\\...\\python.exe' -m promptsuite_shield hook copilot <event>`), because the hooks reference says to use `powershell` on Windows; macOS and Linux keep `exec`/`args`:

1. Reinstall with `python scripts/install.py` (or `python -m pip install --force-reinstall <wheel>`), then run `python -m promptsuite_shield init --apply`. It rewrites old hooks in place.
2. Start a new Copilot session (hooks are read per session; `/restart-session` also works).
3. Run `python -m promptsuite_shield doctor`. It reports a hook whose interpreter no longer exists (that case cannot fail open, because the process never starts).

**If it still fails** the sandbox cannot read your Python. Grant read access (user settings, or `/sandbox` > Filesystem, absolute paths, the whole subtree is included, no wildcards):

- The folder that holds `python.exe` and its standard library. Pythons under `%LOCALAPPDATA%\Programs\Python` are covered by the sandbox's "Allow dev tool access" toggle (on by default). Pythons from uv, a venv or another drive need an explicit read-only entry.
- Read/write for the data folder `%LOCALAPPDATA%\promptsuite-shield` if you want events logged. If it is denied the hook still exits 0 (fail-open) but cannot log.
- Managed machines: ask the admin to allow those paths in the organization policy. Settings marked `(managed)` are read-only for you.

**Check first:** `python -m promptsuite doctor` (Windows) warns when the hook interpreter is not on `PATH` or under `%LOCALAPPDATA%\Programs`, and when `PATH`, `PYTHONPATH`, `GOPATH` or `JAVA_HOME` list folders that do not exist. "Allow dev tool access" makes those folders readable, so a missing one is our suspected (unverified) trigger for `0x80070002` even when Python itself is readable. Remove the stale entries and start a new session.

**Last resorts:** remove only this tool's Copilot hooks with `python -m promptsuite_shield uninstall --copilot`, or turn the sandbox off with `/sandbox disable` (not possible when your organization sets `sandbox.allowBypass` to false).

Hooks fail open: if PromptSuite Shield itself errors, the hook exits 0 and Copilot continues (unless you set `config fail-closed on`).

## Install, update, and uninstall

### Install

Easiest: `python scripts/install.py` (asks yes/no, installs every tool one by one; uv optional). By hand:

```sh
python -m pip install ./promptsuite_shield-<version>-py3-none-any.whl
python -m promptsuite_shield init --apply                                   # create config + Claude Code and Copilot CLI hooks
python -m promptsuite_shield on && python -m promptsuite_shield doctor
```

### Update

```sh
python -m pip install --force-reinstall ./promptsuite_shield-<version>-py3-none-any.whl
python -m promptsuite_shield init --apply                                           # refresh hooks safely
```

### Uninstall

Remove hooks first, then uninstall the package:

```sh
python -m promptsuite_shield uninstall                  # removes hooks, keeps config and events.jsonl
python -m promptsuite_shield uninstall --purge          # also deletes local data (asks for DELETE; --yes skips)
python -m pip uninstall promptsuite-shield
```

## Docs

[Rules & presets](docs/rules.md) · [`CHANGELOG.md`](CHANGELOG.md)
