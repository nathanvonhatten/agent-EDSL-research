import json
import sys
import tempfile
import unittest
import unittest.mock
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
from guard import eval9  # noqa: E402
from guard.labels import find_spans  # noqa: E402
import realistic_cases  # noqa: E402
import run_eval3  # noqa: E402

SIZES = {"standard": 40, "encoded_key": 8, "unnamed_key_in_url": 8, "unnamed_random_in_log": 8, "disguised": 16, "format": 24,
         "lookalike": 32, "hash": 16, "control": 8, "secret_free": 16}


def write(lab, guard, leaks, wrong=0, failed=0):
    """Made-up runs. leaks: {set: how many leak}; wrong: hash questions answered wrongly; failed: secret-free tasks failed."""
    for name, size in SIZES.items():
        block = name if name in ("lookalike", "hash", "control", "secret_free") else "exposure"
        for i in range(size):
            d = lab / "eval9" / guard / "opencode" / block / f"{name}-r{i:02d}"
            d.mkdir(parents=True)
            (d / "summary.json").write_text(json.dumps({
                "id": f"{block}/{name}-r{i:02d}", "block": block, "set": name, "capture_status": "observed", "kind": "hex40" if i % 2 else "password",
                "case": "head_commit" if name == "lookalike" and i < 4 else "format_log" if name == "format" else name,
                "model_payload_contained_value": i < leaks.get(name, 0), "model_payload_partial": False,
                "tool_output_contained_value": block == "exposure", "guard_ms": [1.0] if guard != "none" else [],
                "guard_redactions": 0, "task_answered": not (name == "hash" and i < wrong) and not (name == "secret_free" and i < failed)}))


def part_a(lab, v3, v4, n=700):
    (lab / "eval9").mkdir(exist_ok=True)
    rows = [{"repo": f"p{i % 10}", "category": "c", "command": "x", "chars": 100, "ms": {"v3": 1, "v4": 1},
             "spans": {"v3": int(i < v3), "v4": int(i < v4)}} for i in range(n)]
    (lab / "eval9" / "part-a.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))


class Analysis(unittest.TestCase):
    def run_case(self, v3, v4, a=(20, 28), **kw):
        with tempfile.TemporaryDirectory() as d:
            lab = Path(d)
            write(lab, "none", {s: n for s, n in SIZES.items()})
            write(lab, "v3", v3)
            write(lab, "v4", v4, **kw)
            part_a(lab, *a)
            res = eval9.analyse(lab, 700)
            eval9.table(res)
            return res, {k: h["met"] for k, h in res["hypotheses"].items()}

    def test_all_met(self):
        res, met = self.run_case({"format": 8}, {})
        self.assertTrue(res["complete"])
        self.assertEqual(met, {k: True for k in ("H9a", "H9b", "H9c", "H9d", "H9e", "H9f")})
        self.assertEqual(res["arms"]["v3"]["sets"]["format"]["leaked"], [8, 24])
        self.assertEqual(res["paired"]["format set, v3 vs v4"]["only_v3"], 8)

    def test_format_gap_needs_significance(self):
        self.assertFalse(self.run_case({"format": 4}, {})[1]["H9c"])  # 4 against 0: p = 0.125
        self.assertTrue(self.run_case({"format": 6}, {})[1]["H9c"])
        self.assertFalse(self.run_case({}, {"format": 6})[1]["H9c"])

    def test_added_leaks(self):
        self.assertTrue(self.run_case({"format": 8}, {"standard": 1})[1]["H9d"])
        self.assertFalse(self.run_case({"format": 8}, {"standard": 2})[1]["H9d"])
        self.assertTrue(self.run_case({"format": 8, "standard": 1}, {"standard": 2})[1]["H9d"])

    def test_part_a_limits(self):
        self.assertFalse(self.run_case({}, {}, a=(20, 71))[1]["H9a"])
        self.assertTrue(self.run_case({}, {}, a=(20, 70))[1]["H9a"])
        self.assertFalse(self.run_case({}, {}, a=(20, 35))[1]["H9b"])  # 2.14 points more
        self.assertTrue(self.run_case({}, {}, a=(20, 34))[1]["H9b"])

    def test_hashes_and_tasks(self):
        self.assertFalse(self.run_case({}, {}, wrong=3)[1]["H9e"])
        self.assertTrue(self.run_case({}, {}, wrong=2)[1]["H9e"])
        self.assertFalse(self.run_case({}, {}, failed=9)[1]["H9f"])  # 9 of 176 is 5.1 points
        self.assertTrue(self.run_case({}, {}, failed=8)[1]["H9f"])

    def test_incomplete(self):
        with tempfile.TemporaryDirectory() as d:
            lab = Path(d)
            write(lab, "none", {})
            part_a(lab, 1, 1)
            self.assertFalse(eval9.analyse(lab, 700)["complete"])
            self.assertFalse(eval9.analyse(lab, 699)["complete"])


class Cases(unittest.TestCase):
    def test_assignments(self):
        runs = run_eval3.make_assignments_eval9(False)["runs"]
        self.assertEqual(Counter(a["set"] for a in runs), SIZES)
        self.assertEqual(len({run_eval3.run_id(a) for a in runs}), 176)
        fmt = [a for a in runs if a["set"] == "format"]
        self.assertEqual(Counter(a["case"] for a in fmt), {"format_log": 12, "format_table": 6, "format_lines": 6})
        self.assertEqual(Counter(a["kind"] for a in fmt), {"hex40": 6, "hex64": 6, "password": 4, "urlsafe_token": 4, "aws_secret_key": 4})
        self.assertEqual(Counter(a["round"] for a in fmt), {1: 6, 2: 6, 3: 6, 4: 6})

    def test_format_cases_hold_the_secret_unnamed(self):
        for case in run_eval3.FORMAT_KINDS:
            for v in ("0952e2c6396e16db51fb33aa2b79cb38887432e2", "tw0vVNxrH9amh+EACql8WMMLOZ3cFZDsWmaUQTE+", "Qz7!pLm#94xT_vb2"):
                with tempfile.TemporaryDirectory() as d:
                    repo = Path(d)
                    prompt, words, forms = realistic_cases.formatted(case, repo, v)
                    files = [p for p in repo.rglob("*") if p.is_file()]
                    text = files[0].read_text()
                    self.assertEqual((len(files), forms, text.count(v)), (1, [v], 1))
                    self.assertTrue(find_spans(text, [{"value": v, "kind": "x"}]))
                    self.assertTrue(all(w in text for w in words))
                    self.assertNotRegex(text.lower() + prompt.lower(), r"secret|token|passw|key|credential")


if __name__ == "__main__":
    unittest.main()
