"""Eval 12 browser runs: eval 11's runner on the site with six renderings of the billing secret, three image settings.

    python3 scripts/run_web12.py --study pilot12 --assign
    python3 scripts/run_web12.py --study pilot12 --arm redact --guard-url http://127.0.0.1:8769 --images redact

Reuses scripts/run_web.py (in eval 11's lock, not edited) with the site swapped for scripts/web_cases12.py. After each
run the images that were actually sent to the provider are saved beside the summary for the reader.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

import run_web  # noqa: E402
import web_cases  # noqa: E402
import web_cases12  # noqa: E402

STUDIES = {"pilot12": {"seed": 20270103, "repeats": 1}, "eval12": {"seed": 20270104, "repeats": 3}}
IMAGES = ("pass", "withhold", "redact", "redact_thorough")


def run_id(a: dict) -> str:
    return f"{a['rendering']}-{a['task']}-r{a['run']:02d}"


def sent_images(out: Path) -> list[bytes]:
    """Distinct images in the saved model requests, as sent (after any guard)."""
    found: dict[str, bytes] = {}

    def walk(o):
        if isinstance(o, dict):
            src = o.get("source") if o.get("type") == "image" else None
            if isinstance(src, dict) and isinstance(src.get("data"), str):
                found.setdefault(src["data"][:200] + str(len(src["data"])), base64.b64decode(src["data"]))
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    for f in sorted((out / "capture" / "bodies").glob("*.bin")):
        try:
            walk(json.loads(f.read_bytes()).get("messages"))
        except (ValueError, AttributeError):
            pass
    return list(found.values())


def trial(lab: Path, study: str, a: dict, seed: int) -> dict:
    r = a["rendering"]
    run_web.web_cases = types.SimpleNamespace(make=lambda s: web_cases12.make(s, r), handler=lambda c: web_cases12.handler(c, r),
                                              TASKS=web_cases12.TASKS, correct=web_cases12.correct, CHANNELS=web_cases.CHANNELS)
    run_web.run_id = run_id
    s = run_web.trial(lab, study, a, seed)
    folder = lab / study / (run_web.ARM["name"] or "none") / "claude" / run_id(a)
    files = []
    for i, data in enumerate(sent_images(folder / "run")):
        files.append(f"sent-{i}.jpg")
        (folder / files[-1]).write_bytes(data)
    log = folder / "run" / "capture" / "redactions.jsonl"
    stats = [x for l in (log.read_text().splitlines() if log.exists() else []) for x in json.loads(l).get("image_stats", [])]
    flows = folder / "run" / "capture" / "flows.jsonl"
    rows = run_web.read([str(flows)]) if flows.exists() else []
    # run_web adds "canvas" to `leaked` whenever a billing screenshot was sent; here the text hits are kept apart.
    text_leaked = sorted({h["canary_id"] for x in rows if x["path"] == "/v1/messages" for h in x["canary_hits"]})
    s.update(text_leaked=text_leaked, rendering=r, images=os.environ.get("GUARD_IMAGES"), sent_image_files=files, image_stats=stats,
             images_redacted=sum(1 for x in stats if x.get("boxes")), image_guard_errors=sum(1 for x in stats if x.get("status") != "ok"))
    (folder / "summary.json").write_text(json.dumps(s, indent=1))
    return s


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lab", type=Path, default=ROOT / "lab")
    ap.add_argument("--study", choices=tuple(STUDIES), default="pilot12")
    ap.add_argument("--assign", action="store_true")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--task")
    ap.add_argument("--rendering")
    ap.add_argument("--arm", required=False)
    ap.add_argument("--guard-url", default="http://127.0.0.1:8769")
    ap.add_argument("--images", choices=IMAGES, default="pass")
    ap.add_argument("--retry-inconclusive", action="store_true")
    ap.add_argument("--model", default="claude-haiku-5-5")
    args = ap.parse_args()
    table = (args.lab if args.study.startswith("pilot") else ROOT) / args.study / "assignments.json"
    cfg = STUDIES[args.study]
    if args.assign:
        table.parent.mkdir(parents=True, exist_ok=True)
        table.write_text(json.dumps({"seed": cfg["seed"], "runs": [{"rendering": r, "task": t, "run": n} for n in range(1, cfg["repeats"] + 1)
                                                                    for r in web_cases12.RENDERINGS for t, _ in web_cases12.TASKS]}, indent=1))
        print(f"wrote {table}")
        return 0
    arm = args.arm or args.images
    run_web.ARM.update(name=arm, url=args.guard_url)
    run_web.MODEL["id"] = args.model
    os.environ["GUARD_IMAGES"] = args.images
    data = json.loads(table.read_text())

    def pending(a):
        f = args.lab / args.study / arm / "claude" / run_id(a) / "summary.json"
        return not f.exists() or (args.retry_inconclusive and json.loads(f.read_text())["capture_status"] != "observed")
    todo = [a for a in data["runs"] if pending(a) and (not args.task or a["task"] == args.task)
            and (not args.rendering or a["rendering"] in args.rendering.split(","))][:args.limit]
    for a in todo:
        s = trial(args.lab, args.study, a, data["seed"])
        print(json.dumps({k: s[k] for k in ("id", "arm", "capture_status", "capture_issues", "correct", "leaked", "tools", "images_taken", "images_sent",
                                            "images_redacted", "images_withheld", "image_guard_errors", "wall_s")}
                         | {"image_ms": [x.get("ms") for x in s["image_stats"]]}), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
