"""Time the span tagger on this machine with several backends, and check 8-bit ONNX keeps its accuracy.

Backends: torch CPU, torch MPS (Apple GPU), ONNX Runtime fp32 and dynamic int8 on CPU.
Latency is per tool output on a sample of real outputs (their real length mix), one output at a time,
as a hook would see them.

    .venv-guard/bin/python -m guard.bench_mac --model lab/guard-models/tagger-v2 --threshold 0.5
"""
from __future__ import annotations

import argparse
import json
import random
import statistics
import time
from pathlib import Path

import numpy as np
import torch
from transformers import AutoModelForTokenClassification, AutoTokenizer

from guard.evaluate import datasets, score


class Backend:
    """Wraps a logits function; turns text into redaction spans the same way as guard.train_tagger.Tagger."""

    def __init__(self, tok, logits_fn, threshold=0.5, min_len=8, max_len=512, stride=64, token_mask_fn=None):
        self.tok, self.logits_fn, self.t, self.min_len, self.max_len, self.stride = tok, logits_fn, threshold, min_len, max_len, stride
        self.token_mask_fn = token_mask_fn

    def __call__(self, text: str) -> list[tuple[int, int]]:
        if not text:
            return []
        return self.batch([text])[0]

    def batch(self, texts: list[str]) -> list[list[tuple[int, int]]]:
        if not texts:
            return []
        enc = self.tok(texts, truncation=True, max_length=self.max_len, stride=self.stride, padding=True,
                       return_overflowing_tokens=True, return_offsets_mapping=True, return_tensors="np")
        ids = enc["input_ids"].astype(np.int64, copy=False)
        attention = enc["attention_mask"].astype(np.int64, copy=False)
        if self.token_mask_fn is None:
            logits = self.logits_fn(ids, attention)
            e = np.exp(logits - logits.max(-1, keepdims=True))
            marked = (e / e.sum(-1, keepdims=True))[..., 1] >= self.t
        else:
            marked = self.token_mask_fn(ids, attention, self.t)
        masks = [bytearray(len(text)) for text in texts]
        for sample, offsets, selected in zip(enc["overflow_to_sample_mapping"], enc["offset_mapping"], marked, strict=True):
            mask = masks[sample]
            for a, b in offsets[selected].tolist():
                if b > a:
                    mask[a:b] = b"\x01" * (b - a)
        return [self.spans(text, mask) for text, mask in zip(texts, masks, strict=True)]

    def spans(self, text: str, mask: bytearray) -> list[tuple[int, int]]:
        spans, start = [], None
        for i, m in enumerate(mask + b"\x00"):
            if m and start is None:
                start = i
            elif not m and start is not None:
                if i + 1 < len(mask) and mask[i + 1] and not text[i].isspace():
                    continue
                if i - start >= self.min_len:
                    spans.append((start, i))
                start = None
        return spans


def torch_fn(model, device):
    model = model.to(device).eval()

    @torch.no_grad()
    def fn(ids, mask):
        out = model(input_ids=torch.from_numpy(ids).to(device), attention_mask=torch.from_numpy(mask).to(device)).logits
        return out.float().cpu().numpy()
    return fn


def torch_mask_fn(model, device, *, max_windows=16):
    model = model.to(device).eval()

    @torch.inference_mode()
    def fn(ids, attention, threshold):
        selected = []
        for start in range(0, len(ids), max_windows):
            stop = start + max_windows
            batch_ids = torch.from_numpy(ids[start:stop]).to(device)
            batch_attention = torch.from_numpy(attention[start:stop]).to(device)
            logits = model(input_ids=batch_ids, attention_mask=batch_attention).logits.float()
            selected.append((logits.softmax(dim=-1)[..., 1] >= threshold).cpu().numpy())
        return np.concatenate(selected)

    return fn


def export_onnx(model, tok, out: Path) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    path = out / "tagger.onnx"
    if not path.exists():
        enc = tok("token=abc123", return_tensors="pt")
        torch.onnx.export(model.cpu().eval(), (enc["input_ids"], enc["attention_mask"]), str(path),
                          input_names=["input_ids", "attention_mask"], output_names=["logits"],
                          dynamic_axes={"input_ids": {0: "b", 1: "t"}, "attention_mask": {0: "b", 1: "t"},
                                        "logits": {0: "b", 1: "t"}}, opset_version=17, dynamo=False)
    q = out / "tagger-int8.onnx"
    if not q.exists():
        from onnxruntime.quantization import QuantType, quantize_dynamic
        quantize_dynamic(str(path), str(q), weight_type=QuantType.QInt8)
    return path


def ort_fn(path: Path, providers=("CPUExecutionProvider",)):
    import onnxruntime as ort
    opts = ort.SessionOptions()
    opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    sess = ort.InferenceSession(str(path), opts, providers=list(providers))
    return lambda ids, mask: sess.run(["logits"], {"input_ids": ids, "attention_mask": mask})[0]


def timeit(backend, texts, warmup=5):
    for t in texts[:warmup]:
        backend(t)
    times = []
    for t in texts:
        t0 = time.perf_counter()
        backend(t)
        times.append(1000 * (time.perf_counter() - t0))
    times.sort()
    return {"p50_ms": statistics.median(times), "p95_ms": times[int(0.95 * (len(times) - 1))], "mean_ms": statistics.mean(times)}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", default="lab/guard-data")
    ap.add_argument("--model", default="lab/guard-models/tagger-v2")
    ap.add_argument("--threshold", type=float, default=0.5)
    ap.add_argument("--sample", type=int, default=300)
    args = ap.parse_args(argv)
    torch.set_num_threads(max(1, torch.get_num_threads()))
    tok = AutoTokenizer.from_pretrained(args.model)
    model = AutoModelForTokenClassification.from_pretrained(args.model)
    sets = datasets(Path(args.data))
    real = [r["text"] for r in sets["real: all"]]
    sample = random.Random(0).sample(real, min(args.sample, len(real)))
    lengths = sorted(len(t) for t in sample)
    print(f"sample: {len(sample)} real outputs, median {lengths[len(lengths) // 2]} chars, p95 {lengths[int(0.95 * len(lengths))]} chars")

    onnx = export_onnx(model, tok, Path(args.model) / "onnx")
    backends = {"torch cpu fp32": Backend(tok, torch_fn(model, "cpu"), args.threshold)}
    if torch.backends.mps.is_available():
        backends["torch mps fp32"] = Backend(tok, torch_fn(AutoModelForTokenClassification.from_pretrained(args.model), "mps"), args.threshold)
    backends["onnx cpu fp32"] = Backend(tok, ort_fn(onnx), args.threshold)
    backends["onnx cpu int8"] = Backend(tok, ort_fn(onnx.with_name("tagger-int8.onnx")), args.threshold)

    results = {}
    for name, b in backends.items():
        results[name] = timeit(b, sample)
        print(f"{name:16} p50 {results[name]['p50_ms']:6.1f} ms   p95 {results[name]['p95_ms']:6.1f} ms   mean {results[name]['mean_ms']:6.1f} ms", flush=True)

    acc = {}
    for name in ("torch mps fp32" if "torch mps fp32" in backends else "torch cpu fp32", "onnx cpu int8"):
        acc[name] = {ds: score(backends[name], sets[ds]) for ds in ("real: all", "synthetic dev", "synthetic held-out")}
        for ds, m in acc[name].items():
            print(f"{name:16} {ds:20} recall {100 * m['secret_recall']:5.1f}%  false alarms {100 * m['false_alarms']:4.1f}%", flush=True)
    size = {p.name: round(p.stat().st_size / 1e6, 1) for p in (Path(args.model) / "onnx").glob("*.onnx")}
    print("onnx sizes MB:", size)
    Path(args.data, "results", "bench_mac.json").write_text(json.dumps({"latency": results, "accuracy": acc, "onnx_mb": size}, indent=1))


if __name__ == "__main__":
    main()
