"""Off-the-shelf scanner baseline: Gitleaks with its default rules, scored like the project's own guards.

Run after the results (not pre-registered). Each tool output is written to its own file, Gitleaks scans the folder,
and every reported secret is marked at each place it occurs in that output. Scoring is guard.evaluate.score.

    .venv-guard/bin/python -m guard.scanner_baseline            # needs `gitleaks` on PATH and lab/ data

Writes counts only to paper/baselines/gitleaks.json.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
from pathlib import Path

from guard.evaluate import score


def gitleaks(texts: list[str]) -> list[list[tuple[int, int]]]:
    """One list of (start, end) spans per text."""
    with tempfile.TemporaryDirectory() as d:
        root = Path(d) / "outputs"
        root.mkdir()
        for i, t in enumerate(texts):
            (root / f"out-{i}.txt").write_text(t)
        report = Path(d) / "report.json"
        subprocess.run(["gitleaks", "dir", str(root), "--no-banner", "-l", "error", "-f", "json", "-r", str(report),
                        "--exit-code", "0", "-i", d], check=True, cwd=d)
        findings = json.loads(report.read_text() or "[]")
    spans: list[list[tuple[int, int]]] = [[] for _ in texts]
    for f in findings:
        i = int(Path(f["File"]).stem.split("-")[1])
        text, secret = texts[i], f["Secret"]
        found, pos = False, text.find(secret) if secret else -1
        while pos >= 0:
            spans[i].append((pos, pos + len(secret)))
            found, pos = True, text.find(secret, pos + 1)
        if not found:  # a decoded finding: mark the reported lines' match instead
            lines = text.split("\n")
            start = sum(len(l) + 1 for l in lines[:f["StartLine"] - 1]) + max(f["StartColumn"] - 1, 0)
            end = sum(len(l) + 1 for l in lines[:f["EndLine"] - 1]) + f["EndColumn"]
            if 0 <= start < end <= len(text):
                spans[i].append((start, end))
    return spans


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--eval3", type=Path, default=Path("lab/guard-data/eval3.jsonl"))
    ap.add_argument("--real", type=Path, default=Path("lab/real/outputs/eval9"))
    ap.add_argument("--model", type=Path, default=Path("lab/guard-models/tagger-v4"))
    ap.add_argument("--out", type=Path, default=Path("paper/baselines/gitleaks.json"))
    ap.add_argument("--no-guard", action="store_true", help="skip guard v4 (needs the model)")
    args = ap.parse_args(argv)
    rows = [json.loads(l) for l in args.eval3.read_text().splitlines()]
    real = [json.loads(l) for f in sorted(args.real.glob("*.jsonl")) for l in f.read_text().splitlines()]
    version = subprocess.run(["gitleaks", "version"], capture_output=True, text=True).stdout.strip()
    guards = {"gitleaks": None}
    if not args.no_guard:
        from guard.server import load_backend
        guards["guard_v4"] = load_backend("guard_v4", args.model, 0.9)
    subsets = {
        "exposure": [r for r in rows if r["block"] == "exposure"],
        "exposure_neutral_names": [r for r in rows if r["block"] == "exposure" and r["naming"] == "neutral"],
        "exposure_telling_names": [r for r in rows if r["block"] == "exposure" and r["naming"] == "telling"],
        "secret_free_and_control": [r for r in rows if r["block"] in ("secret_free", "control")],
    }
    result = {"gitleaks_version": version, "config": "default", "eval3": {}, "real_project_outputs": {}}
    for name, fn in guards.items():
        if fn is None:
            answers = {id(r): s for r, s in zip(rows, gitleaks([r["text"] for r in rows]))}
            redactor_for = lambda sub: (lambda text, it=iter([answers[id(r)] for r in sub]): next(it))
            changed = sum(bool(s) for s in gitleaks([r["output"] for r in real]))
        else:
            redactor_for = lambda sub, fn=fn: (lambda text: [tuple(s[:2]) for s in fn(text)])
            changed = sum(bool(fn(r["output"], r.get("command"))) for r in real)
        for sub_name, sub in subsets.items():
            m = score(redactor_for(sub), sub)
            result["eval3"].setdefault(sub_name, {})[name] = {
                "outputs": m["outputs"], "secrets": m["secrets"], "caught": round((m["secret_recall"] or 0) * m["secrets"]),
                "recall": m["secret_recall"], "recall_ci": m["secret_recall_ci"], "false_alarms": m["false_alarms"]}
        result["real_project_outputs"][name] = {"outputs": len(real), "changed": changed}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=1) + "\n")
    print(json.dumps(result, indent=1))


if __name__ == "__main__":
    main()
