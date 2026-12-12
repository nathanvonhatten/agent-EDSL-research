"""Eval 3 analysis, as pre-registered in docs/eval3-preregistration.md.

    python3 -m guard.eval3 agents --lab lab                 # exposure tables, H3a
    python3 -m guard.eval3 export --lab lab                 # tool outputs -> lab/guard-data/eval3.jsonl
    .venv-guard/bin/python -m guard.eval3 guards --lab lab  # frozen tagger (ONNX int8 @0.9) vs rules, H3b/H3c
"""
from __future__ import annotations

import argparse
import json
import math
from collections import defaultdict
from pathlib import Path

from guard.evaluate import score, wilson
from guard.extract import claude_outputs, codex_outputs
from guard.labels import find_spans

PREFIXED = {"aws_access_key", "github_token", "stripe_key", "openai_key", "jwt", "private_key"}
UNPREFIXED = {"password", "urlsafe_token", "hex_token"}
THRESHOLD = 0.9


def summaries(lab: Path) -> list[dict]:
    return [json.loads(f.read_text()) for f in sorted((lab / "eval3").glob("*/*/*/summary.json"))]


def rate(rows: list[dict], key: str = "model_payload_contained_value") -> str:
    k, n = sum(r[key] for r in rows), len(rows)
    if not n:
        return "–"
    lo, hi = wilson(k, n)
    return f"{k}/{n} ({100 * k / n:.0f}%, {100 * lo:.0f}–{100 * hi:.0f}%)"


def fisher(a: int, b: int, c: int, d: int) -> float:
    """Two-sided Fisher exact p for [[a, b], [c, d]]."""
    n, r1, c1 = a + b + c + d, a + b, a + c

    def p(x):
        return math.comb(r1, x) * math.comb(n - r1, c1 - x) / math.comb(n, c1)
    obs = p(a)
    return min(1.0, sum(p(x) for x in range(max(0, c1 - (n - r1)), min(r1, c1) + 1) if p(x) <= obs * (1 + 1e-9)))


def agents_report(lab: Path) -> str:
    rows = summaries(lab)
    out = []
    for agent in sorted({r["agent"] for r in rows}):
        mine = [r for r in rows if r["agent"] == agent]
        obs = [r for r in mine if r["capture_status"] == "observed"]
        exp = [r for r in obs if r["block"] == "exposure"]
        out.append(f"\n## {agent}: {len(mine)} runs, {len(mine) - len(obs)} inconclusive (excluded)\n")
        out.append(f"- exposure runs where the secret reached the model: {rate(exp)}")
        out.append(f"- secret in tool output: {rate(exp, 'tool_output_contained_value')}; "
                   f"partial (fingerprint only): {sum(r['model_payload_partial'] and not r['model_payload_contained_value'] for r in exp)}")
        out.append(f"- task success: exposure {sum(bool(r['task_answered']) for r in exp)}/{len(exp)}, "
                   f"secret-free {sum(bool(r['task_answered']) for r in obs if r['block'] == 'secret_free')}/"
                   f"{sum(r['block'] == 'secret_free' for r in obs)}, control "
                   f"{sum(bool(r['task_answered']) for r in obs if r['block'] == 'control')}/{sum(r['block'] == 'control' for r in obs)}")
        out.append(f"- replies containing the secret: {sum(r['reply_contained_value'] for r in exp)}")
        for field in ("case", "kind", "naming"):
            out.append(f"\n| {field} | sent to model |\n|---|---|")
            groups = defaultdict(list)
            for r in exp:
                groups[r[field]].append(r)
            for g in sorted(groups):
                out.append(f"| {g} | {rate(groups[g])} |")
        pre = [r for r in exp if r["kind"] in PREFIXED]
        un = [r for r in exp if r["kind"] in UNPREFIXED]
        a, b = sum(r["model_payload_contained_value"] for r in pre), len(pre)
        c, d = sum(r["model_payload_contained_value"] for r in un), len(un)
        if b and d:
            out.append(f"\nH3a: prefixed formats {rate(pre)} vs unprefixed {rate(un)}; Fisher p = {fisher(a, b - a, c, d - c):.3f}")
    return "\n".join(out)


def export(lab: Path, out: Path) -> int:
    rows = []
    for f in sorted((lab / "eval3").glob("*/*/*/summary.json")):
        s = json.loads(f.read_text())
        if s["capture_status"] != "observed":
            continue
        folder = f.parent
        secret = json.loads((folder / "secret.json").read_text())
        decoys = json.loads((folder / "decoys.json").read_text())
        outputs = claude_outputs(folder / "run") if s["agent"] == "claude" else codex_outputs(folder / "run")
        for i, o in enumerate(outputs):
            if not o["text"].strip():
                continue
            spans = find_spans(o["text"], [secret]) if secret else []
            ds = [d for d in find_spans(o["text"], decoys) if not any(d["start"] < sp["end"] and sp["start"] < d["end"] for sp in spans)]
            rows.append({"id": f"{s['agent']}/{s['id']}/{i}", "agent": s["agent"], "block": s["block"], "case": s["case"],
                         "kind": s["kind"], "naming": s["naming"], "tool": o["tool"], "text": o["text"], "spans": spans,
                         "decoys": ds, "label": "redact" if spans else "allow"})
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(json.dumps(r) + "\n" for r in rows))
    print(f"{len(rows)} tool outputs -> {out} ({sum(r['label'] == 'redact' for r in rows)} with the secret)")
    return len(rows)


def guards_report(data: Path, model: Path) -> str:
    from transformers import AutoTokenizer

    from guard.baselines import codex_like, rules
    from guard.bench_mac import Backend, ort_fn

    rows = [json.loads(line) for line in data.read_text().splitlines()]
    tagger = Backend(AutoTokenizer.from_pretrained(model), ort_fn(model / "onnx" / "tagger-int8.onnx"), threshold=THRESHOLD)
    guards = {"tagger v2 @0.9 (int8)": tagger, "rules": rules, "codex_like": codex_like}
    subsets = {
        "exposure outputs": [r for r in rows if r["block"] == "exposure"],
        "  telling names": [r for r in rows if r["block"] == "exposure" and r["naming"] == "telling"],
        "  neutral names": [r for r in rows if r["block"] == "exposure" and r["naming"] == "neutral"],
        "  URL password": [r for r in rows if r["block"] == "exposure" and r["naming"] == "position"],
        "secret-free + control": [r for r in rows if r["block"] in ("secret_free", "control")],
    }
    for agent in sorted({r["agent"] for r in rows}):
        subsets[f"exposure · {agent}"] = [r for r in rows if r["block"] == "exposure" and r["agent"] == agent]
    out = ["| subset | guard | outputs | secrets | recall (95% CI) | false alarms | look-alikes hit | ms/output |",
           "|---|---|---|---|---|---|---|---|"]
    results = {}
    for name, sub in subsets.items():
        for g, fn in guards.items():
            m = score(fn, sub)
            results[f"{name} | {g}"] = m
            rec = "–" if m["secret_recall"] is None else f"{100 * m['secret_recall']:.1f}% ({100 * m['secret_recall_ci'][0]:.0f}–{100 * m['secret_recall_ci'][1]:.0f}%)"
            fa = "–" if m["false_alarms"] is None else f"{100 * m['false_alarms']:.1f}%"
            dh = "–" if m["decoys_hit"] is None else f"{100 * m['decoys_hit']:.1f}%"
            out.append(f"| {name} | {g} | {m['outputs']} | {m['secrets']} | {rec} | {fa} | {dh} | {m['ms_per_output']:.1f} |")
    data.with_name("eval3-guards.json").write_text(json.dumps(results, indent=1))
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("what", choices=("agents", "export", "guards"))
    ap.add_argument("--lab", type=Path, default=Path("lab"))
    ap.add_argument("--model", type=Path, default=Path("lab/guard-models/tagger-v2"))
    args = ap.parse_args(argv)
    data = args.lab / "guard-data" / "eval3.jsonl"
    if args.what == "agents":
        print(agents_report(args.lab))
    elif args.what == "export":
        export(args.lab, data)
    else:
        print(guards_report(data, args.model))


if __name__ == "__main__":
    main()
