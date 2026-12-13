import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from guard import eval7  # noqa: E402

SIZES = {"standard": 40, "encoded_key": 8, "unnamed_key_in_url": 8, "unnamed_random_in_log": 8,
         "lookalike": 32, "control": 8, "secret_free": 16}


def write(lab, guard, leaks, redacted=0, failed=0, skip=0):
    """Made-up results. leaks: {set: how many leak}; redacted/failed: how many look-alike runs."""
    n = 0
    for name, size in SIZES.items():
        block = name if name in ("lookalike", "control", "secret_free") else "exposure"
        for i in range(size):
            n += 1
            if n <= skip:
                continue
            d = lab / "eval7" / guard / "opencode" / block / f"{name}-r{i:02d}"
            d.mkdir(parents=True)
            (d / "summary.json").write_text(json.dumps({
                "id": f"{block}/{name}-r{i:02d}", "block": block, "set": name, "capture_status": "observed",
                "model_payload_contained_value": i < leaks.get(name, 0), "model_payload_partial": False,
                "tool_output_contained_value": block == "exposure", "guard_ms": [1.0] if guard != "none" else [],
                "guard_redactions": int(name == "lookalike" and i < redacted),
                "task_answered": not (name == "lookalike" and i < failed)}))


class Eval7(unittest.TestCase):
    def run_with(self, combined=None, red=6, failed=4, skip=0):
        with tempfile.TemporaryDirectory() as d:
            lab = Path(d)
            write(lab, "none", {k: 8 for k in SIZES}), write(lab, "rules", {"unnamed_random_in_log": 8}, 8)
            write(lab, "tagger", {"encoded_key": 8}, 4, 4)
            write(lab, "combined", combined or {}, red, failed, skip)
            return eval7.analyse(lab)

    def met(self, **kw):
        return {k: h["met"] for k, h in self.run_with(**kw)["hypotheses"].items()}

    def test_all_met(self):
        r = self.run_with()
        self.assertTrue(r["complete"])
        self.assertTrue(all(h["met"] for h in r["hypotheses"].values()), r["hypotheses"])
        self.assertIn("| encoded_key |", eval7.table(r))
        self.assertEqual(r["paired"]["tagger vs combined, standard set"]["p"], 1.0)

    def test_thresholds(self):
        self.assertTrue(self.met(combined={"encoded_key": 2})["H7a"])                      # 6 vs 0: p = 0.031
        self.assertFalse(self.met(combined={"encoded_key": 3})["H7a"])                     # 5 vs 0: p = 0.062
        self.assertTrue(self.met(combined={"standard": 3})["H7b"])
        self.assertFalse(self.met(combined={"standard": 4})["H7b"])
        self.assertFalse(self.met(red=7)["H7c"])
        self.assertTrue(self.met(failed=6)["H7d"])                                         # 5.0 points
        self.assertFalse(self.met(failed=7)["H7d"])

    def test_combined_worse_is_not_a_win(self):
        self.assertFalse(self.met(combined={"standard": 30})["H7a"])

    def test_missing_runs_are_flagged(self):
        self.assertIn("INCOMPLETE", eval7.table(self.run_with(skip=1)))


if __name__ == "__main__":
    unittest.main()
