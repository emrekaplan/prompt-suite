# Tamper evidence: hash chain and anchors

Prompts can be audited later: each recorded prompt is sealed into a hash chain, and the chain head can be copied outside the data folder.

## What is sealed

- On every hook run (and by `anchor`), new prompts are added to `integrity_log`, oldest first.
- Hashed fields, as a canonical JSON list (so `"ab"+"c"` and `"a"+"bc"` differ): `prompt_id, session_id, client, kind, username, started_at, prompt_sha256, prompt_preview`.
  - `prompt_sha256` is the hash of the full prompt text, so the text is covered even when the stored preview is short or off.
- Not hashed, because they change after the prompt is recorded: tokens, latency, status, model, end time. Hashing them would raise false alarms.
- `chain_hash = SHA-256(previous chain_hash + "\n" + record_hash)`. Editing, deleting or reordering sealed rows breaks the chain at that point.
- Prompts recorded before this feature are **not** certified. They show as "not yet sealed" until the next hook run seals them, and what is sealed is what the database holds at that moment.
- Copilot CLI traces are sealed when finished. The hook-recorded prompt text is sealed immediately. If the trace later absorbs it, `verify` reports it as "missing" (not a failure unless `--strict`).

## Commands

```
python -m promptsuite_telemetry verify [--strict]     # recompute the chain and check anchors; exit 1 on mismatch
python -m promptsuite_telemetry anchor set --file ~/Drive/pt-anchors.jsonl   # destination outside the data folder
python -m promptsuite_telemetry anchor set --git ~/audit-anchors             # local clone of a separate repo
python -m promptsuite_telemetry anchor                # write the head now (seal first); also runs at session end
python -m promptsuite_telemetry anchor show | clear
python -m promptsuite_telemetry export --format csv   # includes record_hash and chain_hash
```

- An anchor line is `{seq, head, count, at}`, appended only when the head changed. No destination is chosen for you.
- With `--git`, each anchor is committed and pushed in the background. The remote's timestamps are third-party evidence; a repo you cannot force-push to is strongest.
- `verify` reports the first record that changed after sealing, a broken chain, and any anchor the log no longer matches (history rewritten or truncated before that anchor).

## What this proves, and what it does not

- It detects an edit to a sealed prompt, deleted or reordered log rows, and, with an anchor, a rewrite of history before the anchor.
- Someone who can write the whole database can recompute the whole chain. Without an anchor this is evidence of accidental or casual changes only.
- An anchor stops that only while the anchor destination is out of the same person's reach. If both are rewritten, nothing is detectable.
- Nothing proves a prompt that was never recorded, or that the recorded username is truthful (it comes from the environment).
- A keyed signature (HMAC with a key held outside the database) or an RFC 3161 timestamp authority would be stronger. Neither is built.
