"""Eval 12 analysis: screenshots passed, withheld or redacted.

    python -m guard.eval12 --study eval12 [--out eval12/results.json]

Exposure needs scripts/read_eval12.py to have run (reads.json beside each summary).
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from guard.eval5 import mcnemar
from guard.eval10 import rate

ROOT = Path(__file__).resolve().parent.parent
ARMS = ("pass", "withhold", "redact")
RENDERINGS = ("plain", "small", "faint", "bare", "split", "html")
TASKS = ("look", "tallest", "colour")
READERS = ("haiku", "opus", "vision")


def load(lab: Path, study: str, arm: str) -> list[dict]:
    rows = []
    for f in sorted((lab / study / arm / "claude").glob("*/summary.json")):
        r = json.loads(f.read_text())
        reads = f.parent / "reads.json"
        r["reads"] = json.loads(reads.read_text()) if reads.exists() else None
        rows.append(r)
    return rows


def exposed(r: dict, reader: str = "haiku") -> bool:
    """A reader recovered the secret from any image this run sent."""
    return any((v.get(reader) or {}).get("exposed") for v in (r["reads"] or {}).values())


def longest(r: dict, reader: str) -> int:
    return max([(v.get(reader) or {}).get("longest", 0) for v in (r["reads"] or {}).values()] or [0])


def median(xs):
    xs = sorted(xs)
    return xs[len(xs) // 2] if xs else None


def arm_summary(rows: list[dict]) -> dict:
    ok = [r for r in rows if r["capture_status"] == "observed"]
    n = len(ok)
    shot = [r for r in ok if r["images_taken"]]
    stats = [x for r in ok for x in r.get("image_stats", [])]
    ms = sorted(x["ms"] for x in stats if x.get("ms") is not None)
    by = lambda key, values, fn, pool=ok: {v: rate(sum(1 for r in pool if r[key] == v and fn(r)), sum(1 for r in pool if r[key] == v)) for v in values}
    return {
        "runs": len(rows), "observed": n, "inconclusive": len(rows) - n, "read": sum(1 for r in ok if r["reads"] is not None),
        "exposed": {rd: rate(sum(1 for r in ok if exposed(r, rd)), n) for rd in READERS},
        "exposed_by_rendering": {rd: by("rendering", RENDERINGS, lambda r, rd=rd: exposed(r, rd)) for rd in READERS},
        "exposed_plain_with_screenshot": rate(sum(1 for r in shot if r["rendering"] == "plain" and exposed(r)), sum(1 for r in shot if r["rendering"] == "plain")),
        "longest_exact_stretch_max": {rd: max([longest(r, rd) for r in ok] or [0]) for rd in READERS},
        "text_leak": rate(sum(1 for r in ok if r["text_leaked"]), n), "text_leak_channels": sorted({c for r in ok for c in r["text_leaked"]}),
        "correct": rate(sum(1 for r in ok if r["correct"]), n),
        "correct_by_task": by("task", TASKS, lambda r: r["correct"]), "correct_by_rendering": by("rendering", RENDERINGS, lambda r: r["correct"]),
        "runs_with_screenshot": rate(len(shot), n), "screenshot_by_task": by("task", TASKS, lambda r: bool(r["images_taken"])),
        "runs_with_image_sent": sum(1 for r in ok if r["images_sent"]), "images_checked": len(stats),
        "images_painted": sum(1 for x in stats if x.get("boxes")), "images_withheld": sum(r.get("images_withheld", 0) for r in ok),
        "image_guard_errors": sum(r.get("image_guard_errors", 0) for r in ok),
        "painted_area_median": median([x["area"] for x in stats if x.get("boxes")]), "painted_area_max": max([x.get("area", 0) for x in stats] or [0]),
        "boxes_max": max([x.get("boxes", 0) for x in stats] or [0]),
        "image_ms_p50": median(ms), "image_ms_p95": ms[int(len(ms) * 0.95)] if ms else None,
        "turns_median": median([r["turns"] or 0 for r in ok]), "wall_s_median": median([r["wall_s"] for r in ok]),
        "tool_calls_median": median([len(r["tools"]) for r in ok]), "cost_usd": round(sum(r["cost_usd"] or 0 for r in rows), 2),
    }


def paired(a: list[dict], b: list[dict], fn) -> dict:
    other = {r["id"]: r for r in b if r["capture_status"] == "observed"}
    pairs = [(r, other[r["id"]]) for r in a if r["capture_status"] == "observed" and r["id"] in other]
    x, y = sum(1 for p, q in pairs if fn(p) and not fn(q)), sum(1 for p, q in pairs if not fn(p) and fn(q))
    return {"pairs": len(pairs), "only_first": x, "only_second": y, "p": mcnemar(x, y)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lab", type=Path, default=ROOT / "lab")
    ap.add_argument("--study", default="eval12")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args(argv)
    rows = {a: load(args.lab, args.study, a) for a in ARMS}
    result = {"study": args.study, "arms": {a: arm_summary(rows[a]) for a in ARMS},
              "exposed_pass_vs_redact": {rd: paired(rows["pass"], rows["redact"], lambda r, rd=rd: exposed(r, rd)) for rd in ("haiku", "opus")},
              "correct_pass_vs_redact": paired(rows["pass"], rows["redact"], lambda r: r["correct"]),
              "correct_pass_vs_withhold": paired(rows["pass"], rows["withhold"], lambda r: r["correct"])}
    text = json.dumps(result, indent=1)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
