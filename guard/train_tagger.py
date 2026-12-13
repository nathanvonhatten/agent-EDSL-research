"""Train a token tagger that marks secret characters in tool output, then score it like the baselines.

Trained on synthetic train only; real runs stay a test set.

    python -m guard.train_tagger --data lab/guard-data --model answerdotai/ModernBERT-base
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import torch
from transformers import (AutoModelForTokenClassification, AutoTokenizer, DataCollatorForTokenClassification, Trainer,
                          TrainerCallback, TrainingArguments)

from guard.evaluate import datasets, load, score
from guard.progress import RUNS, Progress


def token_labels(offsets, spans):
    out = []
    for a, b in offsets:
        if a == b:
            out.append(-100)
        else:
            out.append(int(any(a < sp["end"] and sp["start"] < b for sp in spans)))
    return out


class Rows(torch.utils.data.Dataset):
    def __init__(self, rows, tok, max_len, stride=None):
        """With stride, long texts give overlapping windows, as at inference. Without it they are cut at max_len (v1, v2)."""
        self.items = []
        for r in rows:
            enc = tok([r["text"]], truncation=True, max_length=max_len, return_offsets_mapping=True,
                      **({"stride": stride, "return_overflowing_tokens": True} if stride else {}))
            for ids, mask, offsets in zip(enc["input_ids"], enc["attention_mask"], enc["offset_mapping"]):
                self.items.append({"input_ids": ids, "attention_mask": mask, "labels": token_labels(offsets, r["spans"])})

    def __len__(self):
        return len(self.items)

    def __getitem__(self, i):
        return self.items[i]


class Tagger:
    """Redactor: text -> spans, sliding windows so long outputs are covered end to end."""

    def __init__(self, model, tok, max_len=512, stride=64, threshold=0.5, min_len=0):
        self.model, self.tok, self.max_len, self.stride, self.threshold = model.eval(), tok, max_len, stride, threshold
        self.min_len = min_len  # drop shorter spans: no credential is that short

    @torch.no_grad()
    def __call__(self, text: str) -> list[tuple[int, int]]:
        if not text:
            return []
        enc = self.tok(text, truncation=True, max_length=self.max_len, stride=self.stride, padding=True,
                       return_overflowing_tokens=True, return_offsets_mapping=True, return_tensors="pt")
        dev = self.model.device
        logits = self.model(input_ids=enc["input_ids"].to(dev), attention_mask=enc["attention_mask"].to(dev)).logits
        probs = logits.float().softmax(-1)[..., 1].cpu()
        mask = bytearray(len(text))
        for w in range(probs.shape[0]):
            for (a, b), p in zip(enc["offset_mapping"][w].tolist(), probs[w].tolist()):
                if b > a and p >= self.threshold:
                    mask[a:b] = b"\x01" * (b - a)
        spans, start = [], None
        for i, m in enumerate(mask + b"\x00"):
            if m and start is None:
                start = i
            elif not m and start is not None:
                # bridge one-character gaps inside a token run (tokenizers sometimes split mid-secret)
                if i + 1 < len(mask) and mask[i + 1] and not text[i].isspace():
                    continue
                if i - start >= self.min_len:
                    spans.append((start, i))
                start = None
        return spans


class ProgressCallback(TrainerCallback):
    def __init__(self, progress: Progress):
        self.p = progress

    def on_train_begin(self, args, state, control, **kw):
        self.p.update(phase="training", total_steps=state.max_steps, force=True)

    def on_step_end(self, args, state, control, **kw):
        self.p.update(step=state.global_step, epoch=round(state.epoch or 0, 3))

    def on_log(self, args, state, control, logs=None, **kw):
        if logs and "loss" in logs:
            self.p.loss(logs["loss"])
            self.p.update(lr=logs.get("learning_rate"))
        if logs and "eval_loss" in logs:
            self.p.update(eval_loss=round(logs["eval_loss"], 4), force=True)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", default="lab/guard-data")
    ap.add_argument("--model", default="answerdotai/ModernBERT-base")
    ap.add_argument("--name", default="tagger")
    ap.add_argument("--epochs", type=float, default=3)
    ap.add_argument("--batch", type=int, default=16)
    ap.add_argument("--lr", type=float, default=5e-5)
    ap.add_argument("--max-len", type=int, default=512)
    ap.add_argument("--stride", type=int, help="train on every window of long texts, overlapping by this many tokens (v3)")
    ap.add_argument("--train-file", default="synth-train.jsonl")
    ap.add_argument("--min-len", type=int, default=8, help="drop predicted spans shorter than this")
    args = ap.parse_args(argv)
    data, out = Path(args.data), RUNS / args.name
    p = Progress(args.name, kind=f"span tagger · {args.train_file}", model=args.model, epochs=args.epochs)
    try:
        tok = AutoTokenizer.from_pretrained(args.model)
        cuda = torch.cuda.is_available()  # otherwise an Apple GPU, in full precision
        model = AutoModelForTokenClassification.from_pretrained(args.model, num_labels=2).to("cuda" if cuda else "mps")
        p.update(message="tokenizing", force=True)
        train = Rows(load(data / args.train_file), tok, args.max_len, args.stride)
        dev = Rows(load(data / "synth-dev.jsonl"), tok, args.max_len)
        targs = TrainingArguments(output_dir=str(out / "ckpt"), num_train_epochs=args.epochs, learning_rate=args.lr,
                                  per_device_train_batch_size=args.batch, per_device_eval_batch_size=32, bf16=cuda,
                                  warmup_steps=max(1, int(0.06 * args.epochs * len(train) / args.batch)), weight_decay=0.01, logging_steps=10, eval_strategy="epoch",
                                  save_strategy="no", report_to=[], disable_tqdm=True)
        trainer = Trainer(model=model, args=targs, train_dataset=train, eval_dataset=dev,
                          data_collator=DataCollatorForTokenClassification(tok), callbacks=[ProgressCallback(p)])
        t0 = time.time()
        trainer.train()
        p.update(train_seconds=round(time.time() - t0, 1), message="saving", force=True)
        trainer.save_model(str(out / "model"))
        tok.save_pretrained(str(out / "model"))

        tagger = Tagger(model, tok, max_len=args.max_len, min_len=args.min_len)
        sets = datasets(data)
        results = {}
        for ds, rows in sets.items():
            counter = {"n": 0}

            def counted(text, _c=counter, _ds=ds, _n=len(rows)):
                _c["n"] += 1
                p.update(scoring={"dataset": _ds, "done": _c["n"], "total": _n})
                return tagger(text)

            p.update(phase="scoring", force=True)
            results[ds] = score(counted, rows)
            p.state["results"][ds] = results[ds]
            p.write(force=True)
        (out / "results.json").write_text(json.dumps(results, indent=1))
        p.update(phase="done", scoring=None, message="finished", force=True)
    except Exception as e:  # surface the failure on the dashboard, then re-raise
        p.update(phase="error", message=f"{type(e).__name__}: {e}"[:300], force=True)
        raise


if __name__ == "__main__":
    main()
