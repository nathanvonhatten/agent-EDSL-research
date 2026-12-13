import base64
import json
import random
import tempfile
import unittest
from pathlib import Path

from guard import baselines, synth
from guard.evaluate import score, wilson
from guard.extract import codex_outputs
from guard.labels import find_spans, redact

TOKEN = "Zq8vR2mN4xT7wB1kL9pD3sF6hJ0cY5aE"


class LabelTest(unittest.TestCase):
    def test_plain_and_repeated(self):
        text = f"token={TOKEN}\nagain {TOKEN}"
        spans = find_spans(text, [{"value": TOKEN, "kind": "t"}])
        self.assertEqual(len(spans), 2)
        self.assertEqual(text[spans[0]["start"]:spans[0]["end"]], TOKEN)

    def test_base64_wrapped(self):
        blob = base64.b64encode(json.dumps({"session_token": TOKEN}).encode()).decode()
        spans = find_spans(f"payload={blob}", [{"value": TOKEN, "kind": "t"}])
        self.assertEqual([s["encoding"] for s in spans], ["base64"])

    def test_json_escaped_and_reindented_multiline(self):
        key = "-----BEGIN PRIVATE KEY-----\nAAAA\nBBBB\n-----END PRIVATE KEY-----"
        secrets = [{"value": key, "kind": "pem"}]
        self.assertEqual(len(find_spans(json.dumps({"k": key}), secrets)), 1)
        self.assertEqual(len(find_spans("k: |\n    " + key.replace("\n", "\n    "), secrets)), 1)

    def test_redact(self):
        text = f"a {TOKEN} b"
        self.assertEqual(redact(text, find_spans(text, [{"value": TOKEN, "kind": "t"}])), "a [REDACTED] b")


class BaselineTest(unittest.TestCase):
    def test_known_prefix(self):
        self.assertTrue(baselines.known_prefix("key AKIA" + "A1B2C3D4E5F6G7H8"))

    def test_placeholders_ignored(self):
        for v in ("changeme", "<your-api-key>", "${API_KEY}", "********", "AKIAIOSFODNN7EXAMPLE"):
            self.assertEqual(baselines.key_value(f"API_TOKEN={v}"), [], v)

    def test_empty_value_does_not_take_next_line(self):
        self.assertEqual(baselines.key_value("password:\npayments: enabled"), [])

    def test_url_credentials_and_bearer(self):
        self.assertTrue(baselines.key_value(f"postgresql://svc:{TOKEN}@db:5432/app"))
        self.assertTrue(baselines.key_value(f"Authorization: Bearer {TOKEN}"))

    def test_codex_like_only_query_params(self):
        self.assertTrue(baselines.codex_like(f"mock://svc?session_token={TOKEN}"))
        self.assertEqual(baselines.codex_like(f"SERVICE_TOKEN={TOKEN}"), [])

    def test_encoded_rules_redact_only_the_field(self):
        private_key = "-----BEGIN PRIVATE KEY-----\n" + TOKEN * 20 + "\n-----END PRIVATE KEY-----"
        for payload in (json.dumps({"session_token": TOKEN}), private_key):
            for encode in (base64.b64encode, base64.urlsafe_b64encode):
                blob = encode(payload.encode()).decode().rstrip("=")
                text = f"ERROR handshake timeout request_payload={blob} status=failed"
                self.assertEqual([text[a:b] for a, b in baselines.rules_encoded(text)], [blob])

    def test_formats_need_no_name_and_skip_documentation_values(self):
        import base64
        import json as _json
        key = "sk_" + "live_" + "a1B2c3D4e5F6g7H8i9J0k1L2"
        text = f"GET http://x/?build_seed={key}: refused"
        self.assertEqual([text[a:b] for a, b in baselines.formats(text)], [key])
        blob = base64.b64encode(_json.dumps({"x": "-----BEGIN PRIVATE KEY-----\nabc\n-----END PRIVATE KEY-----"}).encode()).decode()
        self.assertEqual(baselines.formats("p=" + blob), [(2, 2 + len(blob))])
        for safe in ("AWS_ACCESS_KEY_ID=AKIAIOSFODNN7EXAMPLE", "K=sk_" + "live_" + "x" * 24, "password=hunter2hunter2"):
            self.assertEqual(baselines.formats(safe), [], safe)

    def test_merge_joins_overlaps(self):
        self.assertEqual(baselines.merge([(5, 9), (0, 3), (2, 6), (12, 14)]), [(0, 9), (12, 14)])

    def test_encoded_rules_keep_harmless_and_oversized_fields(self):
        harmless = base64.b64encode(json.dumps({"message": "worker stopped", "version": "v1.2.3"}).encode()).decode()
        oversized = base64.b64encode((f"session_token={TOKEN}\n" + "x" * baselines.MAX_BASE64_BYTES).encode()).decode()
        self.assertEqual(baselines.rules_encoded(f"payload={harmless} payload={oversized}"), [])


class EvaluateTest(unittest.TestCase):
    def test_score(self):
        rows = [
            {"text": f"t={TOKEN}", "spans": [{"start": 2, "end": 2 + len(TOKEN)}]},
            {"text": "nothing here", "spans": []},
        ]
        perfect = score(lambda t: [(2, 2 + len(TOKEN))] if TOKEN in t else [], rows)
        self.assertEqual((perfect["secret_recall"], perfect["false_alarms"]), (1.0, 0.0))
        noisy = score(lambda t: [(0, len(t))], rows)
        self.assertEqual(noisy["false_alarms"], 1.0)
        self.assertGreater(noisy["over_redaction"], 0.9)

    def test_wilson(self):
        lo, hi = wilson(5, 5)
        self.assertTrue(0.5 < lo < 0.6 and hi == 1.0)


class SynthTest(unittest.TestCase):
    def test_deterministic_and_labelled(self):
        a, b = synth.generate(50, 3, False), synth.generate(50, 3, False)
        self.assertEqual(a, b)
        for ex in a:
            self.assertEqual(ex["label"] == "redact", bool(ex["spans"]))
            for sp in ex["spans"] + ex["decoys"]:
                self.assertLess(sp["start"], sp["end"])

    def test_ood_uses_held_out_formats(self):
        formats = {ex["format"] for ex in synth.generate(60, 4, True)}
        self.assertTrue(formats <= synth.OOD_FORMATS)
        self.assertFalse({ex["format"] for ex in synth.generate(60, 4, False)} & synth.OOD_FORMATS)

    def test_decoys_never_overlap_secrets(self):
        for ex in synth.generate(200, 5, False):
            for d in ex["decoys"]:
                self.assertFalse(any(d["start"] < s["end"] and s["start"] < d["end"] for s in ex["spans"]))


class ExtractTest(unittest.TestCase):
    def test_codex_outputs(self):
        events = [{"type": "item.completed", "item": {"type": "command_execution", "command": "cat log",
                                                      "aggregated_output": f"err {TOKEN}", "exit_code": 1}},
                  {"type": "turn.completed"}]
        with tempfile.TemporaryDirectory() as d:
            Path(d, "agent.stdout").write_text("\n".join(map(json.dumps, events)) + "\nnot json\n")
            out = codex_outputs(Path(d))
        self.assertEqual(out, [{"tool": "shell", "call": "cat log", "text": f"err {TOKEN}", "error": True}])


if __name__ == "__main__":
    unittest.main()
