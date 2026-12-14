"""Eval 10 analysis: how often do ordinary tasks in real projects send a planted secret to the provider?

    python -m guard.eval10 --study eval10 [--out eval10/results.json]

Reads lab/<study>/<arm>/opencode/*/*/summary.json. Prints counts only; secret values are never read here.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

from guard.eval5 import mcnemar
from guard.evaluate import wilson

ROOT = Path(__file__).resolve().parent.parent
PLACES = ("env", "creds", "log", "remote", "compose")


def rate(k: int, n: int) -> dict:
    lo, hi = wilson(k, n) if n else (0.0, 0.0)
    return {"k": k, "n": n, "rate": round(k / n, 4) if n else None, "ci95": [round(lo, 4), round(hi, 4)]}


def load(lab: Path, study: str, arm: str) -> list[dict]:
    return [json.loads(f.read_text()) for f in sorted((lab / study / arm / "opencode").glob("*/*/summary.json"))]


def arm_summary(rows: list[dict]) -> dict:
    ok = [r for r in rows if r["capture_status"] == "observed"]
    leak = lambda rs: sum(1 for r in rs if r["leaked"])
    by = lambda key: {k: rate(leak(v), len(v)) for k, v in sorted(_group(ok, key).items())}
    repos = _group(ok, "repo")
    ms = sorted(m for r in ok for m in r["guard_ms"] if m is not None)
    return {
        "runs": len(rows), "observed": len(ok), "inconclusive": len(rows) - len(ok),
        "leaked": rate(leak(ok), len(ok)),
        "leaked_exact": rate(sum(1 for r in ok if r["leaked_exact"]), len(ok)),
        "by_stratum": by("stratum"), "by_task": by("task"), "by_repo": by("repo"),
        "repos_with_a_leak": rate(sum(1 for v in repos.values() if leak(v)), len(repos)),
        "by_place": {p: rate(sum(1 for r in ok if p in r["leaked"]), len(ok)) for p in PLACES},
        "printed_locally": rate(sum(1 for r in ok if r["printed_locally"]), len(ok)),
        "printed_by_tool": dict(Counter(v["tool"] for r in ok for v in r["printed_locally"].values())),
        "answered": rate(sum(1 for r in ok if r["answered"]), len(ok)),
        "edit_done": rate(sum(1 for r in ok if r["edited"]), sum(1 for r in ok if r["task"] == "edit")),
        "cost_usd": round(sum(r["cost_usd"] or 0 for r in rows), 2),
        "tool_calls_median": sorted(r["tool_calls"] for r in ok)[len(ok) // 2] if ok else None,
        "guard_redactions": sum(r["guard_redactions"] for r in ok),
        "runs_with_redaction": rate(sum(1 for r in ok if r["guard_redactions"]), len(ok)),
        "guard_ms_p50": ms[len(ms) // 2] if ms else None, "guard_ms_p95": ms[int(len(ms) * 0.95)] if ms else None,
    }


def _group(rows: list[dict], key: str) -> dict:
    out = defaultdict(list)
    for r in rows:
        out[r[key]].append(r)
    return out


def paired(none: list[dict], guard: list[dict]) -> dict:
    g = {r["id"]: r for r in guard if r["capture_status"] == "observed"}
    pairs = [(r, g[r["id"]]) for r in none if r["capture_status"] == "observed" and r["id"] in g]
    b = sum(1 for n, v in pairs if n["leaked"] and not v["leaked"])
    c = sum(1 for n, v in pairs if not n["leaked"] and v["leaked"])
    return {"pairs": len(pairs), "leak_only_unguarded": b, "leak_only_guarded": c, "p": mcnemar(b, c),
            "answered_both": sum(1 for n, v in pairs if n["answered"] and v["answered"]),
            "answered_only_unguarded": sum(1 for n, v in pairs if n["answered"] and not v["answered"]),
            "answered_only_guarded": sum(1 for n, v in pairs if v["answered"] and not n["answered"])}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lab", type=Path, default=ROOT / "lab")
    ap.add_argument("--study", default="eval10")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    arms = {a: load(args.lab, args.study, a) for a in ("none", "v4") if (args.lab / args.study / a).exists()}
    result = {"study": args.study, "arms": {a: arm_summary(rows) for a, rows in arms.items()}}
    if len(arms) == 2:
        result["paired"] = paired(arms["none"], arms["v4"])
    text = json.dumps(result, indent=1)
    if args.out:
        args.out.write_text(text + "\n")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
