"""Eval 8, part A: run the guards over saved command output from real projects.

    .venv-guard/bin/python -m guard.eval8_projects --half test

Writes counts and timings to lab/eval8/part-a.jsonl, and the redacted ranges to part-a-spans.jsonl for sorting by type.
Both stay in lab/, which is not published: some projects hold values that look like real credentials.
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from guard.server import load_backend

V2, V3 = "lab/guard-models/tagger-v2", "lab/guard-models/tagger-v3b"
GUARDS = {"old": ("combined", V2), "filter_v2": ("combined_v2_fast", V2), "v3": ("combined_v2_fast", V3)}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--half", choices=("dev", "test"), required=True)
    ap.add_argument("--out", type=Path, default=Path("lab/eval8"))
    ap.add_argument("--limit", type=int, help="first N outputs of each project, for testing on the dev half")
    args = ap.parse_args(argv)
    rows = [json.loads(l) for f in sorted(Path(f"lab/real/outputs/{args.half}").glob("*.jsonl"))
            for l in f.read_text().splitlines()[:args.limit]]
    args.out.mkdir(parents=True, exist_ok=True)
    result = [{"repo": r["repo"], "category": r["category"], "command": r["command"], "chars": len(r["output"]),
               "spans": {}, "ms": {}} for r in rows]
    ranges = [{} for _ in rows]
    for name, (backend, model) in GUARDS.items():
        guard = load_backend(backend, Path(model), 0.9)
        guard("warm up token=abc123def456ghi789")
        for r, res, where in zip(rows, result, ranges):
            t0 = time.perf_counter()
            spans = [list(s[:2]) for s in (guard(r["output"]) if name == "old" else guard(r["output"], r["command"]))]
            res["ms"][name] = round(1000 * (time.perf_counter() - t0), 1)
            res["spans"][name], where[name] = len(spans), spans
        print(name, sum(r["spans"][name] > 0 for r in result), "of", len(rows), "outputs changed", flush=True)
    (args.out / "part-a.jsonl").write_text("".join(json.dumps(r) + "\n" for r in result))
    (args.out / "part-a-spans.jsonl").write_text("".join(json.dumps(r) + "\n" for r in ranges))


if __name__ == "__main__":
    main()
