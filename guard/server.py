"""Guard service: POST /redact {"texts": [...]} -> {"spans": [[[start, end], ...], ...], "ms": float}.

One process holds the model, so hooks and the proxy pay no load time per call.

    # Mac, 8-bit ONNX on CPU (the frozen eval 3 guard)
    .venv-guard/bin/python -m guard.server --backend onnx --model lab/guard-models/tagger-v2 --port 8765
    # PC, same tagger on the GPU (reach it from the Mac with ssh -L)
    python -m guard.server --backend torch --model ~/guard/runs/tagger-v2/model --port 8765
    # the same tagger plus known credential formats (eval 7)
    .venv-guard/bin/python -m guard.server --backend combined --port 8767
    # rules baseline
    python3 -m guard.server --backend rules --port 8766

Every request is logged (counts and timings, never text) to --log as JSON lines.
"""
from __future__ import annotations

import argparse
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

THRESHOLD = 0.9
BATCH_BACKENDS = ("torch-batch", "torch-batch-bf16")


def load_backend(name: str, model: Path | None, threshold: float):
    if name in ("rules", "rules_encoded"):
        from guard.baselines import BASELINES
        return BASELINES[name]
    from transformers import AutoTokenizer

    from guard.bench_mac import Backend, ort_fn, torch_fn, torch_mask_fn
    tok = AutoTokenizer.from_pretrained(model)
    if name == "combined":  # the tagger's spans plus known credential formats
        from guard.baselines import formats, merge
        tagger = Backend(tok, ort_fn(model / "onnx" / "tagger-int8.onnx"), threshold=threshold)
        return lambda text: merge([*tagger(text), *formats(text)])
    if name == "onnx":
        return Backend(tok, ort_fn(model / "onnx" / "tagger-int8.onnx"), threshold=threshold)
    if name == "torch" or name in BATCH_BACKENDS:
        import torch
        from transformers import AutoModelForTokenClassification
        device = "cuda" if torch.cuda.is_available() else "mps" if torch.backends.mps.is_available() else "cpu"
        if name == "torch":
            return Backend(tok, torch_fn(AutoModelForTokenClassification.from_pretrained(model), device), threshold=threshold)
        if device != "cuda":
            raise RuntimeError(f"{name} requires a CUDA device")
        options = {}
        if name == "torch-batch-bf16":
            if not torch.cuda.is_bf16_supported():
                raise RuntimeError("CUDA device does not support BF16")
            options["torch_dtype"] = torch.bfloat16
        forward = torch_mask_fn(AutoModelForTokenClassification.from_pretrained(model, **options), device)
        return Backend(tok, None, threshold=threshold, token_mask_fn=forward)
    raise ValueError(name)


def make_handler(redactor, lock: threading.Lock, log: Path | None, backend: str):
    def predict(texts):
        if backend in BATCH_BACKENDS:
            return redactor.batch(texts)
        return [redactor(text) for text in texts]

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # keep stderr quiet
            pass

        def _send(self, code: int, obj: dict):
            body = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            self._send(200, {"ok": True, "backend": backend})

        def do_POST(self):
            if self.path != "/redact":
                return self._send(404, {"error": "not found"})
            try:
                texts = json.loads(self.rfile.read(int(self.headers.get("content-length", 0))))["texts"]
            except (ValueError, KeyError):
                return self._send(400, {"error": "expected {\"texts\": [...]}"})
            t0 = time.perf_counter()
            with lock:
                spans = [[list(s[:2]) for s in result] for result in predict(texts)]
            ms = 1000 * (time.perf_counter() - t0)
            if log:
                with lock, log.open("a") as f:
                    f.write(json.dumps({"ts": time.time(), "texts": len(texts), "chars": sum(map(len, texts)),
                                        "redacted": sum(map(len, spans)), "ms": round(ms, 2)}) + "\n")
            self._send(200, {"spans": spans, "ms": ms, "backend": backend})
    return Handler


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--backend", choices=("onnx", "combined", "torch", "rules", "rules_encoded", *BATCH_BACKENDS), default="onnx")
    ap.add_argument("--model", type=Path, default=Path("lab/guard-models/tagger-v2"))
    ap.add_argument("--threshold", type=float, default=THRESHOLD)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--log", type=Path)
    args = ap.parse_args(argv)
    redactor = load_backend(args.backend, args.model.expanduser(), args.threshold)
    redactor("warm up token=abc123def456ghi789")
    server = ThreadingHTTPServer((args.host, args.port), make_handler(redactor, threading.Lock(), args.log, args.backend))
    print(f"guard server: {args.backend} on http://{args.host}:{args.port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
