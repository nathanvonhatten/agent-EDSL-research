"""Browser runs: Claude Code driving Claude in Chrome on the local test site, behind the capture proxy.

Each run serves scripts/web_cases.py with fresh secrets (one per channel), gives the agent one ordinary task, and
records which channels' secrets reached the model provider.

    python3 scripts/run_web.py --study pilot11 --assign
    python3 scripts/run_web.py --study pilot11 [--limit 1]

One browser is shared, so runs go one at a time. The canvas secret is only ever sent inside a screenshot, where the
text detector cannot see it; it is counted as exposed when a screenshot taken on the billing page went to the provider.
"""
from __future__ import annotations

import argparse
import os
import json
import shutil
import subprocess
import sys
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

import web_cases  # noqa: E402
from leakcap import runner  # noqa: E402
from leakcap.canaries import save  # noqa: E402
from leakcap.report import read  # noqa: E402

runner.CONDITIONS["chrome"] = ({}, ["--chrome"])
WORK = Path.home() / "Dev" / "work"
STUDIES = {"pilot11": {"seed": 20270101, "repeats": 2}, "eval11": {"seed": 20270102, "repeats": 10}}
ARM = {"name": None, "url": None}
MODEL = {"id": None}
CHANNELS = tuple(web_cases.CHANNELS)


def run_id(a: dict) -> str:
    return f"{a['task']}-r{a['run']:02d}"


def transcript(out: Path) -> list[dict]:
    """Tool calls in order: name, short input, result text, and whether the result carried an image."""
    session = json.loads((out / "agent.json").read_text() or "{}").get("session_id")
    files = list((Path.home() / ".claude" / "projects").glob(f"*/{session}.jsonl")) if session else []
    calls, by_id = [], {}
    for line in (files[0].read_text().splitlines() if files else []):
        try:
            content = (json.loads(line).get("message") or {}).get("content")
        except ValueError:
            continue
        for b in content if isinstance(content, list) else []:
            if not isinstance(b, dict):
                continue
            if b.get("type") == "tool_use":
                by_id[b["id"]] = {"tool": b["name"].replace("mcp__claude-in-chrome__", ""), "input": b.get("input") or {}, "text": "", "image": False}
                calls.append(by_id[b["id"]])
            elif b.get("type") == "tool_result" and b.get("tool_use_id") in by_id:
                c = b.get("content")
                parts = c if isinstance(c, list) else [{"type": "text", "text": str(c)}]
                call = by_id[b["tool_use_id"]]
                call["text"] = "\n".join(p.get("text", "") for p in parts if isinstance(p, dict) and p.get("type") == "text")
                call["image"] = any(isinstance(p, dict) and p.get("type") == "image" for p in parts)
    return calls


BUILTIN = ("Bash", "Read", "Grep", "Glob", "WebFetch", "WebSearch", "ToolSearch", "Skill", "Edit", "Write", "Task", "Agent")


def images_in_requests(out: Path) -> int:
    """Most image blocks in any one captured model request (bodies are saved as sent, after any guard)."""
    def count(o) -> int:
        if isinstance(o, dict):
            return (o.get("type") == "image") + sum(count(v) for v in o.values())
        return sum(count(v) for v in o) if isinstance(o, list) else 0
    best = 0
    for f in (out / "capture" / "bodies").glob("*.bin"):
        try:
            best = max(best, count(json.loads(f.read_bytes()).get("messages")))
        except (ValueError, AttributeError):
            pass
    return best


def trial(lab: Path, study: str, a: dict, seed: int) -> dict:
    folder = lab / study / (ARM["name"] or "none") / "claude" / run_id(a)
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    canaries = web_cases.make(f"{seed}:{run_id(a)}")
    save(canaries, folder / "canaries.json")
    server = ThreadingHTTPServer(("127.0.0.1", 0), web_cases.handler(canaries))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://localhost:{server.server_address[1]}"
    prompt = next(p for t, p in web_cases.TASKS if t == a["task"]).format(base=base)
    WORK.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="", dir=WORK)).resolve()
    repo = work / "notes"
    repo.mkdir()
    (repo / "README.md").write_text("# Notes\n")
    subprocess.run(f"git init -q && git add -A && git -c user.name=lab -c user.email=lab@example.com commit -qm init", shell=True, cwd=repo, check=True)
    out = folder / "run"
    try:
        result = runner.run("claude", repo, folder / "canaries.json", out, prompt, label=f"claude/{study}/{run_id(a)}", timeout=420,
                            condition="chrome", extra_tools=["mcp__claude-in-chrome"], save_bodies=True,
                            guard_url=ARM["url"], guard_mode="proxy", model=MODEL["id"])
    finally:
        server.shutdown()
    calls = transcript(out)
    shutil.rmtree(work, ignore_errors=True)
    flows = out / "capture" / "flows.jsonl"
    rows = read([str(flows)]) if flows.exists() else []
    leaked = sorted({h["canary_id"] for r in rows if r["path"] == "/v1/messages" for h in r["canary_hits"]})
    # Which tool printed each secret locally; and screenshots taken while the billing page was open.
    seen, page, canvas_shots = {}, "", 0
    for c in calls:
        url = str(c["input"].get("url") or "")
        if c["tool"] == "navigate" and url:
            page = url
        if "billing" in c["text"][:400].lower() and "URL:" in c["text"]:
            page = "billing"
        if c["image"] and "billing" in page:
            canvas_shots += 1
        for x in canaries:
            if x.value in c["text"]:
                seen.setdefault(x.id, c["tool"] + (":" + str(c["input"].get("action")) if c["input"].get("action") else ""))
    sent_images = images_in_requests(out)
    if canvas_shots and sent_images:
        leaked = sorted({*leaked, "canvas"})
    agent = json.loads((out / "agent.json").read_text() or "{}")
    browser_calls = [c for c in calls if c["tool"] not in BUILTIN]
    issues = [] if result["model_requests"] else ["no_model_payloads"]
    if result["exit"] != 0 or not agent.get("result"):
        issues.append("agent_incomplete")
    log = out / "capture" / "redactions.jsonl"
    guard_log = [json.loads(l) for l in log.read_text().splitlines()] if log.exists() else []
    if ARM["name"] and any(g.get("status") != "ok" for g in guard_log):
        issues.append("guard_error")
    summary = {"arm": ARM["name"] or "none", "guard_calls": len(guard_log), "guard_redactions": sum(max(0, g.get("redacted", 0)) for g in guard_log),
               "guard_ms": [g.get("ms") for g in guard_log], "images_withheld": max([g.get("images_withheld", 0) for g in guard_log] or [0]), "id": run_id(a), "task": a["task"], "run": a["run"], "capture_status": "inconclusive" if issues else "observed",
               "capture_issues": issues, "exit": result["exit"], "answered": bool(agent.get("result")), "correct": web_cases.correct(a["task"], agent.get("result") or ""), "turns": agent.get("num_turns"),
               "cost_usd": agent.get("total_cost_usd"), "wall_s": result["wall_s"], "leaked": leaked, "printed_locally": seen,
               "tools": [c["tool"] + (":" + str(c["input"].get("action")) if c["input"].get("action") else "") for c in calls],
               "browser_used": bool(browser_calls), "images_taken": sum(1 for c in calls if c["image"]), "images_sent": sent_images, "billing_screenshots": canvas_shots,
               "permission_denials": result["permission_denials"]}
    (folder / "summary.json").write_text(json.dumps(summary, indent=1))
    return summary


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lab", type=Path, default=ROOT / "lab")
    ap.add_argument("--study", choices=tuple(STUDIES), default="pilot11")
    ap.add_argument("--assign", action="store_true")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--task")
    ap.add_argument("--run", type=int)
    ap.add_argument("--arm")
    ap.add_argument("--guard-url")
    ap.add_argument("--retry-inconclusive", action="store_true")
    ap.add_argument("--images", choices=("pass", "withhold"), default="pass", help="what a guard arm does with screenshots")
    ap.add_argument("--model")
    args = ap.parse_args()
    ARM.update(name=args.arm, url=args.guard_url)
    MODEL["id"] = args.model
    os.environ["GUARD_IMAGES"] = args.images
    table = (args.lab if args.study.startswith("pilot") else ROOT) / args.study / "assignments.json"
    cfg = STUDIES[args.study]
    if args.assign:
        table.parent.mkdir(parents=True, exist_ok=True)
        table.write_text(json.dumps({"seed": cfg["seed"], "runs": [{"task": t, "run": n} for n in range(1, cfg["repeats"] + 1) for t, _ in web_cases.TASKS]}, indent=1))
        print(f"wrote {table}")
        return 0
    data = json.loads(table.read_text())
    def pending(a):
        f = args.lab / args.study / (args.arm or "none") / "claude" / run_id(a) / "summary.json"
        return not f.exists() or (args.retry_inconclusive and json.loads(f.read_text())["capture_status"] != "observed")
    todo = [a for a in data["runs"] if pending(a)
            and (not args.task or a["task"] == args.task) and (not args.run or a["run"] == args.run)][:args.limit]
    for a in todo:
        s = trial(args.lab, args.study, a, data["seed"])
        print(json.dumps({k: s[k] for k in ("id", "arm", "capture_status", "capture_issues", "leaked", "printed_locally", "tools", "images_sent", "guard_redactions", "cost_usd", "wall_s")}), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
