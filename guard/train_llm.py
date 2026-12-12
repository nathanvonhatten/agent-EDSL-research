"""QLoRA-tune a small instruct model to list the secrets in a tool output (or reply NONE), then score it.

Trained on synthetic train only. Predictions are made in batches; the reported ms/output is batched
throughput, and single-output latency is measured separately on a sample.

    python -m guard.train_llm --data lab/guard-data --model Qwen/Qwen2.5-3B-Instruct
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from unsloth import FastLanguageModel  # import first so its patches apply

import torch
from datasets import Dataset
from transformers import TrainerCallback
from trl import SFTConfig, SFTTrainer

from guard.evaluate import datasets, load, score
from guard.progress import RUNS, Progress

SYSTEM = ("You are a secret-redaction guard for a coding agent. You see one tool output. List every credential, "
          "password, token, private key or encoded secret it contains, copied exactly, one per line. Do not list "
          "placeholders, hashes, commit SHAs, UUIDs, public keys or masked values. If there are none, reply NONE.")
CHUNK, OVERLAP = 4000, 200


def chunks(text: str) -> list[tuple[int, str]]:
    if len(text) <= CHUNK:
        return [(0, text)]
    return [(i, text[i:i + CHUNK]) for i in range(0, len(text), CHUNK - OVERLAP)]


def target(row: dict) -> str:
    secrets = list(dict.fromkeys(row["text"][sp["start"]:sp["end"]] for sp in row["spans"]))
    return "\n".join(secrets) if secrets else "NONE"


def messages(text: str) -> list[dict]:
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": f"Tool output:\n{text}"}]


def spans_from_reply(text: str, reply: str) -> list[tuple[int, int]]:
    out = []
    for line in reply.splitlines():
        s = line.strip()
        if len(s) < 6 or s == "NONE":
            continue
        i = text.find(s)
        while i != -1:
            out.append((i, i + len(s)))
            i = text.find(s, i + 1)
    return out


class ProgressCallback(TrainerCallback):
    def __init__(self, p: Progress):
        self.p = p

    def on_train_begin(self, args, state, control, **kw):
        self.p.update(phase="training", total_steps=state.max_steps, force=True)

    def on_step_end(self, args, state, control, **kw):
        self.p.update(step=state.global_step, epoch=round(state.epoch or 0, 3))

    def on_log(self, args, state, control, logs=None, **kw):
        if logs and "loss" in logs:
            self.p.loss(logs["loss"])
            self.p.update(lr=logs.get("learning_rate"))


@torch.no_grad()
def predict(model, tok, texts: list[str], p: Progress, label: str, batch: int = 16) -> dict[str, list]:
    """Map each distinct text to predicted spans, generating over all chunks in batches."""
    tok.padding_side = "left"
    jobs = [(t, off, c) for t in dict.fromkeys(texts) for off, c in chunks(t)]
    jobs.sort(key=lambda j: len(j[2]))  # similar lengths per batch, less padding
    replies: dict[str, list] = {t: [] for t in dict.fromkeys(texts)}
    for b in range(0, len(jobs), batch):
        part = jobs[b:b + batch]
        prompts = [tok.apply_chat_template(messages(c), tokenize=False, add_generation_prompt=True) for _, _, c in part]
        enc = tok(prompts, return_tensors="pt", padding=True).to("cuda")
        out = model.generate(**enc, max_new_tokens=200, do_sample=False, pad_token_id=tok.pad_token_id)
        for (t, off, c), seq in zip(part, out):
            reply = tok.decode(seq[enc["input_ids"].shape[1]:], skip_special_tokens=True)
            replies[t] += [(a + off, b2 + off) for a, b2 in spans_from_reply(c, reply)]
        p.update(scoring={"dataset": label, "done": min(b + batch, len(jobs)), "total": len(jobs)})
    return replies


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", default="lab/guard-data")
    ap.add_argument("--model", default="Qwen/Qwen2.5-3B-Instruct")
    ap.add_argument("--name", default="qlora-3b")
    ap.add_argument("--epochs", type=float, default=1)
    ap.add_argument("--batch", type=int, default=8)
    ap.add_argument("--lr", type=float, default=2e-4)
    ap.add_argument("--max-len", type=int, default=2048)
    args = ap.parse_args(argv)
    data, out = Path(args.data), RUNS / args.name
    p = Progress(args.name, kind="QLoRA generator", model=args.model, epochs=args.epochs)
    try:
        model, tok = FastLanguageModel.from_pretrained(args.model, max_seq_length=args.max_len, load_in_4bit=True)
        model = FastLanguageModel.get_peft_model(model, r=16, lora_alpha=16, lora_dropout=0,
                                                 target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj",
                                                                 "up_proj", "down_proj"],
                                                 use_gradient_checkpointing="unsloth")
        rows = load(data / "synth-train.jsonl")
        train = Dataset.from_list([{"prompt": messages(r["text"][:CHUNK]),
                                    "completion": [{"role": "assistant", "content": target(r)}]} for r in rows])
        trainer = SFTTrainer(model=model, processing_class=tok, train_dataset=train, callbacks=[ProgressCallback(p)],
                             args=SFTConfig(per_device_train_batch_size=args.batch, num_train_epochs=args.epochs,
                                            learning_rate=args.lr, warmup_steps=20, logging_steps=5,
                                            lr_scheduler_type="cosine", output_dir=str(out / "ckpt"), report_to=[],
                                            save_strategy="no", max_length=args.max_len, bf16=True,
                                            disable_tqdm=True))
        t0 = time.time()
        trainer.train()
        p.update(train_seconds=round(time.time() - t0, 1), message="saving adapter", force=True)
        model.save_pretrained(str(out / "adapter"))
        tok.save_pretrained(str(out / "adapter"))

        FastLanguageModel.for_inference(model)
        p.update(phase="scoring", force=True)
        sets = datasets(data)
        sample = [r["text"] for r in sets["synthetic dev"][:40]]
        t0 = time.time()
        for t in sample:
            predict(model, tok, [t], p, "single-output latency", batch=1)
        single_ms = 1000 * (time.time() - t0) / len(sample)
        results = {}
        for ds, rows in sets.items():
            t0 = time.time()
            preds = predict(model, tok, [r["text"] for r in rows], p, ds)
            per_ms = 1000 * (time.time() - t0) / len(rows)
            m = score(lambda text: preds[text], rows)
            m["ms_per_output"] = per_ms
            m["single_ms_per_output"] = single_ms
            results[ds] = m
            p.state["results"][ds] = m
            p.write(force=True)
        (out / "results.json").write_text(json.dumps(results, indent=1))
        p.update(phase="done", scoring=None, message=f"finished · single-output latency {single_ms:.0f} ms", force=True)
    except Exception as e:
        p.update(phase="error", message=f"{type(e).__name__}: {e}"[:300], force=True)
        raise


if __name__ == "__main__":
    main()
