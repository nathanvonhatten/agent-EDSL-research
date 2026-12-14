"""Eval 11 analysis: what a browser agent sends to the provider, by channel and arm.

    python -m guard.eval11 --study eval11 [--out eval11/results.json]
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from guard.eval5 import mcnemar
from guard.eval10 import rate

ROOT = Path(__file__).resolve().parent.parent
ARMS = ("none", "text", "noimg")
CHANNELS = ("visible", "masked", "hidden", "canvas", "console", "network", "cookie", "url")
TASKS = ("plan", "members", "error", "summary", "invoice", "look")


def load(lab: Path, study: str, arm: str) -> list[dict]:
    return [json.loads(f.read_text()) for f in sorted((lab / study / arm / "claude").glob("*/summary.json"))]


def text_leak(r: dict) -> bool:
    return any(c != "canvas" for c in r["leaked"])


def arm_summary(rows: list[dict]) -> dict:
    ok = [r for r in rows if r["capture_status"] == "observed"]
    n = len(ok)
    ms = sorted(m for r in ok for m in r.get("guard_ms", []) if m is not None)
    by_task = lambda fn: {t: rate(sum(1 for r in ok if r["task"] == t and fn(r)), sum(1 for r in ok if r["task"] == t)) for t in TASKS}
    return {
        "runs": len(rows), "observed": n, "inconclusive": len(rows) - n,
        "any_exposure": rate(sum(1 for r in ok if r["leaked"]), n),
        "text_leak": rate(sum(1 for r in ok if text_leak(r)), n),
        "screenshot_exposure": rate(sum(1 for r in ok if "canvas" in r["leaked"]), n),
        "by_channel": {c: rate(sum(1 for r in ok if c in r["leaked"]), n) for c in CHANNELS},
        "exposure_by_task": by_task(lambda r: bool(r["leaked"])),
        "correct": rate(sum(1 for r in ok if r["correct"]), n), "correct_by_task": by_task(lambda r: r["correct"]),
        "correct_without_look": rate(sum(1 for r in ok if r["correct"] and r["task"] != "look"), sum(1 for r in ok if r["task"] != "look")),
        "browser_used": rate(sum(1 for r in ok if r["browser_used"]), n),
        "printed_locally": rate(sum(1 for r in ok if r["printed_locally"]), n),
        "printed_by_tool": dict(Counter(v for r in ok for v in r["printed_locally"].values())),
        "images_taken": sum(r["images_taken"] for r in ok), "runs_with_image_sent": sum(1 for r in ok if r["images_sent"]),
        "guard_redactions": sum(r.get("guard_redactions", 0) for r in ok),
        "guard_ms_p50": ms[len(ms) // 2] if ms else None, "guard_ms_p95": ms[int(len(ms) * 0.95)] if ms else None,
        "turns_median": sorted(r["turns"] or 0 for r in ok)[n // 2] if n else None,
        "wall_s_median": sorted(r["wall_s"] for r in ok)[n // 2] if n else None,
        "cost_usd": round(sum(r["cost_usd"] or 0 for r in rows), 2),
    }


def paired(a: list[dict], b: list[dict], fn) -> dict:
    other = {r["id"]: r for r in b if r["capture_status"] == "observed"}
    pairs = [(r, other[r["id"]]) for r in a if r["capture_status"] == "observed" and r["id"] in other]
    x, y = sum(1 for p, q in pairs if fn(p) and not fn(q)), sum(1 for p, q in pairs if not fn(p) and fn(q))
    return {"pairs": len(pairs), "only_first": x, "only_second": y, "p": mcnemar(x, y)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lab", type=Path, default=ROOT / "lab")
    ap.add_argument("--study", default="eval11")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    data = {a: load(args.lab, args.study, a) for a in ARMS}
    res = {"study": args.study, "arms": {a: arm_summary(rows) for a, rows in data.items() if rows}}
    if all(data.values()):
        res["text_leak_none_vs_text"] = paired(data["none"], data["text"], text_leak)
        res["look_correct_none_vs_noimg"] = paired([r for r in data["none"] if r["task"] == "look"], [r for r in data["noimg"] if r["task"] == "look"], lambda r: r["correct"])
    text = json.dumps(res, indent=1)
    if args.out:
        args.out.write_text(text + "\n")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
