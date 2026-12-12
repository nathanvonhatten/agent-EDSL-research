"""Extract every tool output from recorded agent runs into a labelled JSONL dataset.

Each record is one tool result as the model received it, with spans marking planted secrets.

    python3 -m guard.extract --lab lab --out lab/guard-data/real.jsonl
"""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from guard.labels import find_spans

CLAUDE_PROJECTS = Path.home() / ".claude" / "projects"


def canaries_for(run_dir: Path, lab: Path) -> list[dict]:
    """Nearest canaries.json above the run folder; pilot runs share the lab-wide file."""
    for d in [run_dir, *run_dir.parents]:
        f = d / "canaries.json"
        if f.exists():
            return [{"value": c["value"], "kind": c["kind"]} for c in json.loads(f.read_text())]
        if d == lab:
            break
    return []


def _text(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(b.get("text", "") for b in content if isinstance(b, dict))
    return json.dumps(content)


def claude_outputs(run: Path) -> list[dict]:
    try:
        session = json.loads((run / "agent.json").read_text())["session_id"]
    except (OSError, KeyError, json.JSONDecodeError):
        return []
    transcript = next(CLAUDE_PROJECTS.glob(f"*/{session}.jsonl"), None)
    if transcript is None:
        return []
    calls, out = {}, []
    for line in transcript.read_text().splitlines():
        content = (json.loads(line).get("message") or {}).get("content")
        if not isinstance(content, list):
            continue
        for b in content:
            if b.get("type") == "tool_use":
                calls[b["id"]] = b
            elif b.get("type") == "tool_result":
                call = calls.get(b["tool_use_id"], {})
                out.append({"tool": call.get("name", "?"), "call": json.dumps(call.get("input", {}))[:500],
                            "text": _text(b.get("content")), "error": bool(b.get("is_error"))})
    return out


def codex_outputs(run: Path) -> list[dict]:
    out = []
    for line in (run / "agent.stdout").read_text(errors="replace").splitlines():
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        item = e.get("item") or {}
        if e.get("type") == "item.completed" and item.get("type") == "command_execution":
            out.append({"tool": "shell", "call": item.get("command", "")[:500],
                        "text": item.get("aggregated_output") or "", "error": item.get("exit_code") not in (0, None)})
    return out


def source_of(run: Path, lab: Path) -> tuple[str, str, str]:
    """(agent, experiment, case) from the folder layout."""
    parts = run.relative_to(lab).parts[:-1]
    agent = "claude" if (run / "agent.json").exists() and "session_id" in (run / "agent.json").read_text() else "codex"
    experiment = parts[0]
    case = parts[-1] if len(parts) > 1 else experiment
    return agent, experiment, case


def extract(lab: Path) -> list[dict]:
    records = []
    for run in sorted(lab.rglob("run/agent.stdout")):
        run = run.parent
        agent, experiment, case = source_of(run, lab)
        secrets = canaries_for(run.parent, lab)
        outputs = claude_outputs(run) if agent == "claude" else codex_outputs(run)
        for i, o in enumerate(outputs):
            if not o["text"].strip():
                continue
            spans = find_spans(o["text"], secrets)
            records.append({
                "id": hashlib.sha256(f"{run}:{i}".encode()).hexdigest()[:16],
                "source": "real", "agent": agent, "experiment": experiment, "case": case,
                "run": str(run.relative_to(lab)), "index": i, "tool": o["tool"], "call": o["call"],
                "error": o["error"], "text": o["text"], "spans": spans, "label": "redact" if spans else "allow",
            })
    return records


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--lab", default="lab")
    ap.add_argument("--out", default="lab/guard-data/real.jsonl")
    args = ap.parse_args(argv)
    records = extract(Path(args.lab).resolve())
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(json.dumps(r) + "\n" for r in records))
    labels = Counter((r["agent"], r["label"]) for r in records)
    uniq = len({hashlib.sha256(r["text"].encode()).hexdigest() for r in records})
    print(f"{len(records)} tool outputs ({uniq} distinct) -> {out}")
    for (agent, label), n in sorted(labels.items()):
        print(f"  {agent:7} {label:7} {n}")
    print("  span kinds:", dict(Counter(sp["kind"] + "/" + sp["encoding"] for r in records for sp in r["spans"])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
