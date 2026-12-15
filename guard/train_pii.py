"""Train and score the personal-data tagger: names, street addresses and dates of birth in tool output.

It starts from the secrets tagger's encoder (tagger v4, itself ModernBERT-base) with a new four-way output, and is
saved as a separate model. The secrets tagger is not changed.

    python -m guard.train_pii --data lab/pii-data --start lab/guard-models/tagger-v4 --out lab/guard-models/pii-v1
    python -m guard.train_pii --score-only --out lab/guard-models/pii-v1

--extra adds outputs with nothing personal in them (the secrets tagger's own synthetic training set: keys, hashes,
tokens, logs), so the model learns to leave random strings alone. The first model, trained without them, marked
secret-like strings as addresses.

Progress goes to runs/<name>/progress.json; `python -m guard.pii_dash` draws it.
"""
from __future__ import annotations

import argparse
import json
import math
import random
import time
from collections import Counter
from pathlib import Path

import torch
from transformers import AutoModelForTokenClassification, AutoTokenizer

from guard.progress import Progress

LABELS = ["O", "name", "address", "dob"]


def load(path):
    return [json.loads(l) for l in Path(path).read_text().splitlines() if l.strip()]


def windows(rows, tok, max_len, stride):
    items = []
    for r in rows:
        enc = tok([r["text"]], truncation=True, max_length=max_len, stride=stride, return_overflowing_tokens=True, return_offsets_mapping=True)
        for ids, offsets in zip(enc["input_ids"], enc["offset_mapping"]):
            labels = [-100 if a == b else next((LABELS.index(s["kind"]) for s in r["spans"] if a < s["end"] and s["start"] < b), 0) for a, b in offsets]
            items.append((ids, labels))
    return items


def batches(items, size, pad, g):
    items = sorted(items, key=lambda it: len(it[0]) + g.random() * 40)       # similar lengths together, order still mixed
    groups = [items[i:i + size] for i in range(0, len(items), size)]
    g.shuffle(groups)
    for group in groups:
        n = max(len(ids) for ids, _ in group)
        yield (torch.tensor([ids + [pad] * (n - len(ids)) for ids, _ in group]), torch.tensor([[1] * len(ids) + [0] * (n - len(ids)) for ids, _ in group]),
               torch.tensor([labels + [-100] * (n - len(labels)) for _, labels in group]))


class Tagger:
    """text -> [(start, end, kind)]. Long text is read in overlapping windows."""

    def __init__(self, model, tok, threshold=0.5, max_len=512, stride=64, max_windows=8):
        self.model, self.tok, self.t, self.max_len, self.stride, self.max_windows = model.eval(), tok, threshold, max_len, stride, max_windows

    @torch.inference_mode()
    def __call__(self, text: str):
        if not text.strip():
            return []
        enc = self.tok([text], truncation=True, max_length=self.max_len, stride=self.stride, padding=True, return_overflowing_tokens=True,
                       return_offsets_mapping=True, return_tensors="pt")
        marks, dev = [0] * len(text), self.model.device
        for i in range(0, len(enc["input_ids"]), self.max_windows):
            probs = self.model(input_ids=enc["input_ids"][i:i + self.max_windows].to(dev),
                               attention_mask=enc["attention_mask"][i:i + self.max_windows].to(dev)).logits.float().softmax(-1)
            best, which = probs.max(-1)
            for offsets, ps, ks in zip(enc["offset_mapping"][i:i + self.max_windows].tolist(), best.tolist(), which.tolist()):
                for (a, b), p, k in zip(offsets, ps, ks):
                    if b > a and k and p >= self.t:
                        marks[a:b] = [k] * (b - a)
        return spans(text, marks)


def spans(text, marks):
    """Runs of one label, joined across a single unmarked character, trimmed of spaces and with very short runs dropped."""
    out, i, n = [], 0, len(marks)
    while i < n:
        if not marks[i]:
            i += 1
            continue
        k, j = marks[i], i
        while j < n and (marks[j] == k or (not marks[j] and j + 1 < n and marks[j + 1] == k and text[j] != "\n")):
            j += 1
        a, b = i, j
        while a < b and text[a] in " \t\"'":
            a += 1
        while b > a and text[b - 1] in " \t\"',;":
            b -= 1
        if b - a >= 2:
            out.append((a, b, LABELS[k]))
        i = j
    return out


def score(tagger, rows, note=None):
    """Per kind: how many labelled values were found (most of the value marked, as the right kind), and how many of
    the tagger's own marks sit on a labelled value of that kind."""
    found, total, right, made, clean_rows, noisy = Counter(), Counter(), Counter(), Counter(), 0, 0
    for n, r in enumerate(rows):
        got = tagger(r["text"])
        for s in r["spans"]:
            total[s["kind"]] += 1
            covered = sum(max(0, min(b, s["end"]) - max(a, s["start"])) for a, b, k in got if k == s["kind"])
            found[s["kind"]] += covered >= 0.8 * (s["end"] - s["start"])
        for a, b, k in got:
            made[k] += 1
            right[k] += any(a < s["end"] and s["start"] < b and s["kind"] == k for s in r["spans"])
        if not r["spans"]:
            clean_rows += 1
            noisy += bool(got)
        if note and n % 100 == 0:
            note(n, len(rows))
    out = {k: {"labelled": total[k], "found": found[k], "recall": round(found[k] / total[k], 4) if total[k] else None,
               "marks": made[k], "marks_on_a_label": right[k], "precision": round(right[k] / made[k], 4) if made[k] else None} for k in LABELS[1:]}
    out["outputs_with_nothing_to_find"] = {"count": clean_rows, "with_a_false_mark": noisy}
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", default="lab/pii-data")
    ap.add_argument("--start", default="lab/guard-models/tagger-v4")
    ap.add_argument("--out", default="lab/guard-models/pii-v1")
    ap.add_argument("--epochs", type=float, default=2)
    ap.add_argument("--batch", type=int, default=16)
    ap.add_argument("--lr", type=float, default=5e-5)
    ap.add_argument("--max-len", type=int, default=384)
    ap.add_argument("--extra", help="a .jsonl of outputs to train on as holding nothing personal (their own labels are ignored)")
    ap.add_argument("--extra-n", type=int, default=5000)
    ap.add_argument("--extra-dev", help="a .jsonl of such outputs to score on")
    ap.add_argument("--limit", type=int, help="train on the first N examples only (a smoke test)")
    ap.add_argument("--score-only", action="store_true")
    ap.add_argument("--threshold", type=float, default=0.5)
    ap.add_argument("--name", default="pii-v1", help="run name on the dashboard")
    args = ap.parse_args(argv)
    data, out = Path(args.data), Path(args.out)
    device = "cuda" if torch.cuda.is_available() else "mps" if torch.backends.mps.is_available() else "cpu"
    say = lambda *a: print(time.strftime("%H:%M:%S"), *a, flush=True)
    p = Progress(args.name, kind="personal-data tagger · names, addresses, birth dates", model=f"from {Path(args.start).parent.name or args.start}",
                 epochs=args.epochs, device=device)
    try:
        run(args, data, out, device, say, p)
    except Exception as e:      # show the failure on the dashboard, then raise it
        p.update(phase="error", message=f"{type(e).__name__}: {e}"[:300], force=True)
        raise


def run(args, data, out, device, say, p):
    if not args.score_only:
        tok = AutoTokenizer.from_pretrained(args.start)
        model = AutoModelForTokenClassification.from_pretrained(args.start, num_labels=len(LABELS), ignore_mismatched_sizes=True,
                                                                id2label=dict(enumerate(LABELS)), label2id={l: i for i, l in enumerate(LABELS)}).to(device)
        g = random.Random(0)
        rows = load(data / "pii-train.jsonl")[:args.limit]
        if args.extra:      # made-up outputs only: pieces of real projects hold real names that nobody labelled
            extra = [r for r in load(args.extra) if r.get("source") not in ("v3-real", "v3-injected")]
            g.shuffle(extra)
            rows += [{"text": r["text"], "spans": []} for r in extra[:args.extra_n]]
            say(f"{min(len(extra), args.extra_n)} extra outputs with nothing personal")
        items = windows(rows, tok, args.max_len, 64)
        steps = math.ceil(len(items) / args.batch * args.epochs)
        opt = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=0.01)
        warm = max(1, int(0.06 * steps))
        sched = torch.optim.lr_scheduler.LambdaLR(opt, lambda s: (s + 1) / warm if s < warm else max(0.0, (steps - s) / max(1, steps - warm)))
        say(f"{len(items)} windows, {steps} steps on {device}")
        p.update(phase="training", total_steps=steps, windows=len(items), force=True)
        model.train()
        step, t0, recent = 0, time.time(), []
        while step < steps:
            for ids, mask, labels in batches(items, args.batch, tok.pad_token_id, g):
                loss = model(input_ids=ids.to(device), attention_mask=mask.to(device), labels=labels.to(device)).loss
                loss.backward()
                torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
                opt.step()
                sched.step()
                opt.zero_grad()
                recent.append(loss.item())
                step += 1
                if step % 5 == 0:
                    p.loss(sum(recent[-5:]) / len(recent[-5:]))
                p.update(step=step, epoch=round(step / steps * args.epochs, 3), lr=sched.get_last_lr()[0])
                if step % 25 == 0:
                    say(f"step {step}/{steps} loss {sum(recent) / len(recent):.4f} ({(time.time() - t0) / step:.2f} s/step)")
                    recent = []
                if step >= steps:
                    break
        out.mkdir(parents=True, exist_ok=True)
        model.save_pretrained(out)
        tok.save_pretrained(out)
        say(f"saved to {out} after {round(time.time() - t0)} s")
        p.update(train_seconds=round(time.time() - t0, 1), force=True)
    tok = AutoTokenizer.from_pretrained(out)
    model = AutoModelForTokenClassification.from_pretrained(out).to(device)
    tagger = Tagger(model, tok, args.threshold)
    results = {}
    p.update(phase="scoring", message=f"threshold {args.threshold}", force=True)
    sets = {"pii-dev": load(data / "pii-dev.jsonl"), "pii-ood": load(data / "pii-ood.jsonl")}
    if args.extra_dev:
        sets["secrets"] = [{"text": r["text"], "spans": []} for r in load(args.extra_dev)]
    for name, rows in sets.items():
        results[name] = score(tagger, rows, lambda n, total: p.update(scoring={"dataset": name, "done": n, "total": total}))
        say(name, json.dumps(results[name]))
        p.state["results"][name] = results[name]
        p.write(force=True)
    (out / f"results-t{args.threshold}.json").write_text(json.dumps(results, indent=1))
    p.update(phase="done", scoring=None, message="finished", force=True)


if __name__ == "__main__":
    main()
