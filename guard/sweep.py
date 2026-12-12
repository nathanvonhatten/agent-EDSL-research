"""Choose the tagger's operating point and test combinations.

1. Threshold sweep: per-character probabilities are computed once per output, then every threshold is scored.
2. tagger + rules: redact what either flags.
3. Cascade: spans the tagger is sure about are kept; unsure ones (max prob between --low and --high) are kept
   only if the QLoRA 3B guard also reports them. Reports how many outputs reach the 3B model.

The operating point is picked on synthetic dev only (the real runs were used for error analysis).

    python -m guard.sweep --tagger tagger-v2 --llm qlora-3b
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import torch
from transformers import AutoModelForTokenClassification, AutoTokenizer

from guard.baselines import rules
from guard.evaluate import datasets, score
from guard.progress import RUNS, Progress

THRESHOLDS = [0.02, 0.05, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 0.95, 0.98, 0.99]


class CharProbs:
    def __init__(self, path: Path, max_len=512, stride=64):
        self.tok = AutoTokenizer.from_pretrained(path)
        self.model = AutoModelForTokenClassification.from_pretrained(path).cuda().eval()
        self.max_len, self.stride = max_len, stride

    @torch.no_grad()
    def __call__(self, text: str) -> list[float]:
        probs = [0.0] * len(text)
        if not text:
            return probs
        enc = self.tok(text, truncation=True, max_length=self.max_len, stride=self.stride, padding=True,
                       return_overflowing_tokens=True, return_offsets_mapping=True, return_tensors="pt")
        out = self.model(input_ids=enc["input_ids"].cuda(), attention_mask=enc["attention_mask"].cuda()).logits
        pr = out.float().softmax(-1)[..., 1].cpu().tolist()
        for w, offsets in enumerate(enc["offset_mapping"].tolist()):
            for (a, b), p in zip(offsets, pr[w]):
                for i in range(a, b):
                    if p > probs[i]:
                        probs[i] = p
        return probs


def spans_at(text: str, probs: list[float], t: float, min_len: int = 8) -> list[tuple[int, int, float]]:
    """Contiguous runs at or above t (bridging single non-space gaps), with each run's max probability."""
    out, start, peak = [], None, 0.0
    n = len(probs)
    for i in range(n + 1):
        on = i < n and probs[i] >= t
        if on:
            if start is None:
                start, peak = i, 0.0
            peak = max(peak, probs[i])
        elif start is not None:
            if i + 1 < n and probs[i + 1] >= t and not text[i].isspace():
                continue
            if i - start >= min_len:
                out.append((start, i, peak))
            start = None
    return out


def overlaps(a, b) -> bool:
    return a[0] < b[1] and b[0] < a[1]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", default="lab/guard-data")
    ap.add_argument("--tagger", default="tagger-v2")
    ap.add_argument("--llm", default="qlora-3b")
    ap.add_argument("--target-fa", type=float, default=0.01, help="max false-alarm rate on synthetic dev")
    ap.add_argument("--low", type=float, default=0.05)
    ap.add_argument("--high", type=float, default=0.9)
    args = ap.parse_args(argv)
    p = Progress("sweep", kind="threshold sweep + combinations", model=args.tagger)
    sets = datasets(Path(args.data))
    cp = CharProbs(RUNS / args.tagger / "model")

    probs: dict[str, dict[str, list[float]]] = {}
    for ds, rows in sets.items():
        probs[ds] = {}
        for i, r in enumerate(rows):
            if r["text"] not in probs[ds]:
                probs[ds][r["text"]] = cp(r["text"])
            p.update(phase="scoring", scoring={"dataset": f"probabilities · {ds}", "done": i + 1, "total": len(rows)})

    curve = {ds: {} for ds in sets}
    for t in THRESHOLDS:
        for ds, rows in sets.items():
            curve[ds][t] = score(lambda text, _ds=ds: [(a, b) for a, b, _ in spans_at(text, probs[_ds][text], t)], rows)
        p.update(scoring={"dataset": "threshold sweep", "done": THRESHOLDS.index(t) + 1, "total": len(THRESHOLDS)})
    dev = curve["synthetic dev"]
    ok = [t for t in THRESHOLDS if dev[t]["false_alarms"] <= args.target_fa]
    best = max(ok, key=lambda t: (dev[t]["secret_recall"], -t)) if ok else 0.5

    combos = {ds: {} for ds in sets}
    for ds, rows in sets.items():
        combos[ds][f"tagger@{best}"] = curve[ds][best]
        combos[ds][f"tagger@{best} + rules"] = score(
            lambda text, _ds=ds: [(a, b) for a, b, _ in spans_at(text, probs[_ds][text], best)] + rules(text), rows)

    # Cascade with the 3B guard on unsure spans.
    from guard import train_llm
    from unsloth import FastLanguageModel
    model, tok = FastLanguageModel.from_pretrained(str(RUNS / args.llm / "adapter"), max_seq_length=2048, load_in_4bit=True)
    FastLanguageModel.for_inference(model)
    for ds, rows in sets.items():
        unsure = sorted({r["text"] for r in rows
                         if any(args.low <= pk < args.high for _, _, pk in spans_at(r["text"], probs[ds][r["text"]], args.low))})
        t0 = time.time()
        llm = train_llm.predict(model, tok, unsure, p, f"cascade · {ds}") if unsure else {}
        llm_ms = 1000 * (time.time() - t0)

        def cascade(text, _ds=ds):
            keep = []
            for a, b, pk in spans_at(text, probs[_ds][text], args.low):
                if pk >= args.high or (text in llm and any(overlaps((a, b), s) for s in llm[text])):
                    keep.append((a, b))
            return keep

        m = score(cascade, rows)
        m["share_sent_to_llm"] = len(unsure) / max(1, len({r["text"] for r in rows}))
        m["llm_ms_per_output"] = llm_ms / len(rows)
        combos[ds][f"cascade {args.low}-{args.high} → 3B"] = m
        p.state["results"][ds] = m
        p.write(force=True)

    out = {"best_threshold": best, "target_fa": args.target_fa, "curve": curve, "combos": combos}
    (RUNS / "sweep" / "results.json").write_text(json.dumps(out, indent=1, default=str))
    p.update(phase="done", scoring=None, message=f"best threshold {best}", force=True)


if __name__ == "__main__":
    main()
