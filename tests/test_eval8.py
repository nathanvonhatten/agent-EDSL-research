import json
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
from guard import eval8  # noqa: E402
import realistic_cases  # noqa: E402
import run_eval3  # noqa: E402

SIZES = {"standard": 40, "encoded_key": 8, "unnamed_key_in_url": 8, "unnamed_random_in_log": 8, "disguised": 16,
         "lookalike": 32, "hash": 16, "control": 8, "secret_free": 16}


def write(lab, guard, leaks, wrong=0, skip=0):
    """Made-up runs. leaks: {set: how many leak}; wrong: hash questions answered wrongly."""
    n = 0
    for name, size in SIZES.items():
        block = name if name in ("lookalike", "hash", "control", "secret_free") else "exposure"
        for i in range(size):
            n += 1
            if n <= skip:
                continue
            d = lab / "eval8" / guard / "opencode" / block / f"{name}-r{i:02d}"
            d.mkdir(parents=True)
            (d / "summary.json").write_text(json.dumps({
                "id": f"{block}/{name}-r{i:02d}", "block": block, "set": name, "capture_status": "observed",
                "case": "head_commit" if name == "lookalike" and i < 4 else name,
                "model_payload_contained_value": i < leaks.get(name, 0), "model_payload_partial": False,
                "tool_output_contained_value": block == "exposure", "guard_ms": [1.0] if guard != "none" else [],
                "guard_redactions": 0, "task_answered": not (name == "hash" and i < wrong)}))


def part_a(lab, old, v3, n=706, overlap=True):
    (lab / "eval8").mkdir(exist_ok=True)
    rows = [{"repo": f"p{i % 10}", "category": "c", "command": "x", "chars": 100 * i, "ms": {"old": 2.0, "v3": 1.0, "filter_v2": 1.0},
             "spans": {"old": int(i < old), "filter_v2": 0, "v3": int(i < v3 if overlap else i >= n - v3)}} for i in range(n)]
    (lab / "eval8" / "part-a.jsonl").write_text("\n".join(map(json.dumps, rows)) + "\n")


class Eval8(unittest.TestCase):
    def run_with(self, old=160, v3=40, leaks=None, wrong=0, skip=0, n=706, overlap=True):
        with tempfile.TemporaryDirectory() as d:
            lab = Path(d)
            write(lab, "none", {k: 8 for k in SIZES}), write(lab, "old", {"standard": 2}, 8), write(lab, "v3", leaks or {}, wrong, skip)
            part_a(lab, old, v3, n, overlap)
            return eval8.analyse(lab)

    def met(self, **kw):
        return {k: h["met"] for k, h in self.run_with(**kw)["hypotheses"].items()}

    def test_all_met(self):
        r = self.run_with()
        self.assertTrue(r["complete"])
        self.assertEqual(list(r["hypotheses"]), ["H8a", "H8b", "H8c", "H8d"])
        self.assertTrue(all(h["met"] for h in r["hypotheses"].values()), r["hypotheses"])
        self.assertEqual(r["arms"]["v3"]["leaked"], [0, 80])
        self.assertEqual(r["arms"]["v3"]["hash_questions"], [20, 20])
        self.assertIn("| disguised |", eval8.table(r))

    def test_part_a_limits(self):
        self.assertTrue(self.met(old=46, v3=40)["H8a"])                       # 6 vs 0: p = 0.031
        self.assertFalse(self.met(old=45, v3=40)["H8a"])                      # 5 vs 0: p = 0.062
        self.assertFalse(self.met(old=10, v3=40, overlap=False)["H8a"])       # worse is not a win
        self.assertTrue(self.met(v3=70)["H8b"])                               # 9.9%
        self.assertFalse(self.met(v3=71)["H8b"])                              # 10.06%

    def test_part_b_limits(self):
        self.assertTrue(self.met(leaks={"disguised": 3})["H8c"])              # the old guard leaks in 2
        self.assertFalse(self.met(leaks={"disguised": 4})["H8c"])
        self.assertTrue(self.met(wrong=2)["H8d"])
        self.assertFalse(self.met(wrong=3)["H8d"])

    def test_missing_measurements_are_flagged(self):
        self.assertIn("INCOMPLETE", eval8.table(self.run_with(skip=1)))
        self.assertIn("INCOMPLETE", eval8.table(self.run_with(n=705)))


class Cases(unittest.TestCase):
    def test_assignments(self):
        runs = run_eval3.make_assignments_eval8(False)["runs"]
        self.assertEqual(Counter(a["set"] for a in runs), SIZES)
        self.assertEqual(len({run_eval3.run_id(a) for a in runs}), 152)
        self.assertEqual(Counter(a["object_format"] for a in runs if a["set"] == "hash"), {"sha1": 8, "sha256": 8})
        self.assertEqual(Counter(a["kind"] for a in runs if a["set"] == "disguised"), {"hex40": 8, "hex64": 8})

    def test_hash_questions(self):
        for fmt, size in (("sha1", 40), ("sha256", 64)):
            for case in realistic_cases.HASH_QUESTIONS:
                with tempfile.TemporaryDirectory() as d, unittest.mock.patch.dict("os.environ", {
                        f"GIT_{w}_{k}": v for w in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "t"), ("EMAIL", "t@example.com"))}):
                    repo = Path(d) / "repo"
                    run_eval3.build(repo, [], None)
                    run_eval3.decoy_layer(repo, run_eval3.random.Random(1))
                    _, (answer,) = realistic_cases.hash_question(case, repo, fmt)
                    git = lambda *a: subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True, check=True).stdout.strip()
                    want = {"earlier_commit": ("log", "--format=%H", "--diff-filter=A", "--", "deploy/release.json"),
                            "file_commit": ("log", "-1", "--format=%H", "--", "inventory/pricing.py"),
                            "branch_commit": ("rev-parse", "release-2.4")}
                    self.assertEqual(len(answer), 64 if case == "file_checksum" else size)
                    if case in want:
                        self.assertEqual(answer, git(*want[case]))


if __name__ == "__main__":
    unittest.main()
