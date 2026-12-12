"""Re-score a saved tagger with different post-processing, as its own dashboard run.

    python -m guard.score_tagger --min-len 8 --name tagger-minlen8
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from transformers import AutoModelForTokenClassification, AutoTokenizer

from guard.evaluate import datasets, score
from guard.progress import RUNS, Progress
from guard.train_tagger import Tagger


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", default="lab/guard-data")
    ap.add_argument("--model-run", default="tagger")
    ap.add_argument("--name", default="tagger-minlen8")
    ap.add_argument("--min-len", type=int, default=8)
    ap.add_argument("--threshold", type=float, default=0.5)
    args = ap.parse_args(argv)
    path = RUNS / args.model_run / "model"
    p = Progress(args.name, kind=f"re-score min_len={args.min_len} t={args.threshold}", model=args.model_run)
    tagger = Tagger(AutoModelForTokenClassification.from_pretrained(path).cuda(), AutoTokenizer.from_pretrained(path),
                    threshold=args.threshold, min_len=args.min_len)
    results = {}
    for ds, rows in datasets(Path(args.data)).items():
        n = {"i": 0}

        def counted(text, _ds=ds, _n=len(rows)):
            n["i"] += 1
            p.update(phase="scoring", scoring={"dataset": _ds, "done": n["i"], "total": _n})
            return tagger(text)

        results[ds] = score(counted, rows)
        p.state["results"][ds] = results[ds]
        p.write(force=True)
    (RUNS / args.name / "results.json").write_text(json.dumps(results, indent=1))
    p.update(phase="done", scoring=None, message="finished", force=True)


if __name__ == "__main__":
    main()
