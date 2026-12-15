"""Redaction regression corpus and fuzzing (tests/redaction/corpus.json).

Every secret kind is generated with a seeded RNG, placed in every context, and must never survive
`redact.redact`, `redact.preview` (including a cut right after the secret) or a full hook run into
SQLite and prompts.jsonl. `keep` lines must pass through unchanged.
"""
import json
import os
import random
import unittest
from pathlib import Path

import recording_on  # noqa: F401  (recording on for hook tests)
from test_manage import DataCase
from test_signals import fire
from test_storage import JsonlCase

from promptsuite_telemetry import jsonl_store, redact

CORPUS = json.loads((Path(__file__).parent / "redaction" / "corpus.json").read_text(encoding="utf-8"))
SEED = int(os.environ.get("REDACTION_FUZZ_SEED", "20261204"))
ROUNDS = int(os.environ.get("REDACTION_FUZZ_ROUNDS", "25"))


def make(spec, rng):
    """(full secret text, the random part that must not survive)."""
    abc = CORPUS["alphabets"][spec["alphabet"]]
    body = "".join(rng.choice(abc) for _ in range(spec["length"]))
    tail = spec.get("suffix", "")
    if "suffix_alphabet" in spec:
        sabc = CORPUS["alphabets"][spec["suffix_alphabet"]]
        tail += "".join(rng.choice(sabc) for _ in range(spec["suffix_length"]))
    return spec["prefix"] + body + tail, body


def leaks(text, body):
    """The random body, or any 12-char window of it, is still visible."""
    if body in text:
        return True
    return any(body[i:i + 12] in text for i in range(0, max(1, len(body) - 11)))


class CorpusTests(unittest.TestCase):
    def test_every_secret_in_every_context_is_redacted(self):
        rng = random.Random(SEED)
        for spec in CORPUS["secrets"]:
            for ctx in CORPUS["contexts"]:
                secret, body = make(spec, rng)
                text = ctx.format(s=secret)
                with self.subTest(kind=spec["name"], context=ctx):
                    out = redact.redact(text)
                    self.assertFalse(leaks(out, body), out)
                    self.assertIn("[REDACTED]", out)

    def test_keep_lines_are_unchanged(self):
        for line in CORPUS["keep"]:
            with self.subTest(line=line):
                self.assertEqual(redact.redact(line), line)

    def test_fuzz_random_surroundings_and_preview_cuts(self):
        rng = random.Random(SEED + 1)
        filler = "abc def ghi\n\t ,;:()[]{}'\"-_./ é✨ 0123456789"
        for _ in range(ROUNDS):
            for spec in CORPUS["secrets"]:
                secret, body = make(spec, rng)
                before = "".join(rng.choice(filler) for _ in range(rng.randint(0, 260)))
                after = "".join(rng.choice(filler) for _ in range(rng.randint(0, 40)))
                text = f"{before} {secret} {after}"
                with self.subTest(kind=spec["name"], seed=SEED):
                    self.assertFalse(leaks(redact.redact(text), body))
                    prev = redact.preview(text) or ""
                    self.assertFalse(leaks(prev, body))
                    self.assertLessEqual(len(prev), redact.PREVIEW_LEN)

    def test_large_and_adversarial_input_stays_fast(self):
        import time
        inputs = ["a" * 200_000, "x://" + "a" * 100_000 + ":", "password=" * 20_000, "Bearer " * 30_000,
                  "-----BEGIN RSA PRIVATE KEY-----" + "A\n" * 50_000, "eyJ" + "a." * 50_000,
                  "Authorization: Basic " * 10_000]
        for text in inputs:
            start = time.perf_counter()
            redact.redact(text)
            self.assertLess(time.perf_counter() - start, 2.0, text[:40])

    def test_corpus_is_well_formed(self):
        names = [s["name"] for s in CORPUS["secrets"]]
        self.assertEqual(len(names), len(set(names)))
        for spec in CORPUS["secrets"]:
            self.assertIn(spec["alphabet"], CORPUS["alphabets"])
            self.assertGreaterEqual(spec["length"], 12, spec["name"])  # leaks() checks 12-char windows
        self.assertTrue(all("{s}" in c for c in CORPUS["contexts"]))


def _corpus_prompts():
    rng = random.Random(SEED + 2)
    out = []
    for spec in CORPUS["secrets"]:
        secret, body = make(spec, rng)
        out.append((f"please debug this: {secret} thanks", body))
    return out


class StoredDataTests(DataCase):
    def test_nothing_secret_reaches_sqlite(self):
        tp = self.tmp / "t.jsonl"
        tp.write_text("")
        base = {"session_id": "s1", "transcript_path": str(tp), "cwd": str(self.tmp)}
        cases = _corpus_prompts()
        for prompt, _ in cases:
            fire({**base, "hook_event_name": "UserPromptSubmit", "prompt": prompt})
        self.conn.commit()
        dump = "\n".join(self.conn.iterdump())
        self.assertGreaterEqual(self.conn.execute("SELECT COUNT(*) FROM prompts").fetchone()[0], len(cases))
        for _, body in cases:
            self.assertFalse(leaks(dump, body))


class StoredJsonlTests(JsonlCase):
    def test_nothing_secret_reaches_prompts_jsonl(self):
        cases = _corpus_prompts()
        for prompt, _ in cases + [("done", "")]:
            self.fire("UserPromptSubmit", prompt=prompt)
        self.assertGreaterEqual(Path(jsonl_store.records_path()).read_text(encoding="utf-8").count("[REDACTED]"),
                                len(cases))
        # every file in the data directory: records, open-prompt state, offsets
        home = Path(jsonl_store.records_path()).parent
        raw = "\n".join(f.read_text(encoding="utf-8", errors="replace") for f in home.rglob("*") if f.is_file())
        for _, body in cases:
            self.assertFalse(leaks(raw, body))
