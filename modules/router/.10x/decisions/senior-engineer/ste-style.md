# Senior Engineer — ste-style

## Approach per task
- **S1** Skill copies `skills/off`: prints exactly `Prompt Router STE for this session: <on|off>`; arg other than on/off → usage line, no marker. `userConfig.ste`: type string, default `auto`, description lists auto/on/off.
- **S3** Router: add marker to step 1 ("latest STE marker wins"); new step after step 5 "Writing style" resolving precedence; rules section; step 6 prompt = original request rewritten + protected text verbatim + reply instruction; step 8 routing line `· STE` before reason; step 7 reuse rewritten prompt. Steps 2–5 untouched so routing runs on the original message.
- Trivial path: when STE on, answer in STE style and add the marker.
- Rules (single list): active voice; one instruction per sentence; instructions ≤ 20 words, descriptions ≤ 25; simple common words, one term per thing; lists for steps; never change code/identifiers/paths/commands/error text/quotes/URLs/numbers; unsure → keep original.
- **S5** Cases put `Prompt Router STE for this session: on` as the first prompt line. Graders: regex `· STE · ` count 1; same `tier`/`tier-effort` as the matching M4 case; `contains` of protected strings in the final reply is weak (reply, not delegation prompt) → add `tool_used Agent input_match` for protected strings in the delegation prompt.

## Tricky parts
- Placeholder `${user_config.ste}` unreplaced under `--plugin-dir`/Copilot → `auto`.
- Routing-line regex in M4 graders: `format` allows `[^·\n]+` fields; ` · STE · reason` still matches (extra field in reason part). Verify with a run.
