# Copilot OTel compatibility fixtures

These JSONL files pin the Copilot exporter shapes accepted by the importer:

- `otlp-json.jsonl`: OTLP JSON export with typed `AnyValue` attributes and
  alternate token aliases.
- `flat-sdk.jsonl`: flat SDK records with camel-case and snake-case context and
  timestamps.
- `malformed-shapes.jsonl`: invalid envelopes and JSON followed by a valid span.
  The malformed records must be logged without hiding later records.

Keep these fixtures small and deterministic. Update them when an upstream
Copilot schema change should become a supported compatibility contract.
