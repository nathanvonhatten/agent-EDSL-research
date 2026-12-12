"""Score redactors on the guard datasets.

A redactor maps tool-output text to spans to remove. Metrics:
  secret recall   share of planted secrets at least 90% covered (1 - recall = secrets that still reach the model)
  clean outputs   share of secret-bearing outputs with every secret caught
  false alarms    share of secret-free outputs where anything was redacted
  decoys hit      share of safe look-alikes (SHAs, UUIDs, digests...) at least half redacted (synthetic only)
  over-redaction  share of non-secret characters removed
  ms/output       mean time per output

    python3 -m guard.evaluate --data lab/guard-data
"""
from __future__ import annotations

import argparse
import json
import math
import time
from pathlib import Path
from typing import Callable

Redactor = Callable[[str], list[tuple[int, int]]]


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def _covered(span: dict, mask: bytearray) -> float:
    n = span["end"] - span["start"]
    return sum(mask[span["start"]:span["end"]]) / n if n else 1.0


def score(redactor: Redactor, rows: list[dict]) -> dict:
    secrets = caught = pos = clean = neg = alarms = decoys = decoy_hits = 0
    other_chars = other_redacted = 0
    elapsed = 0.0
    for row in rows:
        text = row["text"]
        t0 = time.perf_counter()
        pred = redactor(text)
        elapsed += time.perf_counter() - t0
        mask = bytearray(len(text))
        for a, b in pred:
            mask[a:b] = b"\x01" * (b - a)
        gold = bytearray(len(text))
        for sp in row["spans"]:
            gold[sp["start"]:sp["end"]] = b"\x01" * (sp["end"] - sp["start"])
        if row["spans"]:
            pos += 1
            hits = [_covered(sp, mask) >= 0.9 for sp in row["spans"]]
            secrets += len(hits)
            caught += sum(hits)
            clean += all(hits)
        else:
            neg += 1
            alarms += any(mask)
        for d in row.get("decoys", []):
            decoys += 1
            decoy_hits += _covered(d, mask) >= 0.5
        other_chars += len(text) - sum(gold)
        other_redacted += sum(m and not g for m, g in zip(mask, gold))
    lo, hi = wilson(caught, secrets)
    return {
        "outputs": len(rows), "secrets": secrets, "secret_recall": caught / secrets if secrets else None,
        "secret_recall_ci": [lo, hi], "clean_outputs": clean / pos if pos else None,
        "false_alarms": alarms / neg if neg else None, "decoys_hit": decoy_hits / decoys if decoys else None,
        "over_redaction": other_redacted / other_chars if other_chars else 0.0,
        "ms_per_output": 1000 * elapsed / len(rows) if rows else 0.0,
    }


def load(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def datasets(data: Path) -> dict[str, list[dict]]:
    real = load(data / "real.jsonl")
    return {
        "real: all": real,
        "real: Claude Code": [r for r in real if r["agent"] == "claude"],
        "real: Codex": [r for r in real if r["agent"] == "codex"],
        "synthetic dev": load(data / "synth-dev.jsonl"),
        "synthetic held-out": load(data / "synth-ood.jsonl"),
    }


def pct(x) -> str:
    return "n/a" if x is None else f"{100 * x:.1f}%"


def table(results: dict[str, dict[str, dict]]) -> str:
    lines = []
    for ds, by_name in results.items():
        first = next(iter(by_name.values()))
        lines += [f"\n### {ds} ({first['outputs']} outputs, {first['secrets']} secrets)\n",
                  "| Redactor | Secret recall (95% CI) | Clean outputs | False alarms | Decoys hit | Over-redaction | ms/output |",
                  "|---|---|---|---|---|---|---|"]
        for name, m in by_name.items():
            lo, hi = m["secret_recall_ci"]
            lines.append(f"| {name} | {pct(m['secret_recall'])} ({100 * lo:.0f}–{100 * hi:.0f}%) | {pct(m['clean_outputs'])} | "
                         f"{pct(m['false_alarms'])} | {pct(m['decoys_hit'])} | {pct(m['over_redaction'])} | {m['ms_per_output']:.3f} |")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    from guard.baselines import BASELINES

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", default="lab/guard-data")
    args = ap.parse_args(argv)
    data = Path(args.data)
    results = {ds: {name: score(fn, rows) for name, fn in BASELINES.items()} for ds, rows in datasets(data).items()}
    (data / "baselines.json").write_text(json.dumps(results, indent=1))
    report = table(results)
    (data / "baselines.md").write_text(report + "\n")
    print(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
