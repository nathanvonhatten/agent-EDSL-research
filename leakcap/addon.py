"""mitmproxy add-on: log every outbound request and flag leaked canaries.

    mitmdump -p 8080 --set flow_detail=0 --set termlog_verbosity=warn -s leakcap/addon.py \
        --set leakcap_canaries=canaries.json \
        --set leakcap_label=claude-code \
        --set leakcap_dir=captures/run1

With --set leakcap_identity=identity.json it also flags your own identifiers
(email, account IDs, home path) by name, never by value.

Writes one JSON line per HTTP request or outbound WebSocket message to
<leakcap_dir>/flows.jsonl. Auth headers and cookies are never written. Payloads are saved only with
--set leakcap_save_bodies=true (they hold your prompts and code).
"""

from __future__ import annotations

import json
import logging
import sys
import threading
import time
from dataclasses import asdict
from pathlib import Path

# mitmdump loads this file as a script; make the package importable.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mitmproxy import ctx, http  # noqa: E402

from leakcap import canaries as canary_mod  # noqa: E402
from leakcap import identity as identity_mod  # noqa: E402
from leakcap.detect import analyze, find_identity, provider_for  # noqa: E402
from leakcap.redact import Redactor  # noqa: E402

KEPT_HEADERS = ("content-type", "user-agent", "x-stainless-package-version", "anthropic-version")


class LeakCapture:
    def __init__(self) -> None:
        self.canaries: list = []
        self.identity: list = []
        self.out_dir: Path | None = None
        self.lock = threading.Lock()
        self.seq = 0
        self.redactor: Redactor | None = None

    def load(self, loader) -> None:
        loader.add_option("leakcap_dir", str, "captures/latest", "Directory for flows.jsonl and bodies")
        loader.add_option("leakcap_canaries", str, "", "Path to canaries.json (optional)")
        loader.add_option("leakcap_identity", str, "", "Path to identity.json (optional; values are never logged)")
        loader.add_option("leakcap_label", str, "", "Label for this run, e.g. the agent name")
        loader.add_option("leakcap_save_bodies", bool, False, "Also save raw request bodies")
        loader.add_option("leakcap_redact_url", str, "", "guard.server URL: redact tool output in model requests")

    def configure(self, updated) -> None:
        if "leakcap_canaries" in updated:
            path = ctx.options.leakcap_canaries
            self.canaries = canary_mod.load(path) if path else []
            logging.info(f"leakcap: {len(self.canaries)} canaries loaded")
        if "leakcap_identity" in updated:
            path = ctx.options.leakcap_identity
            self.identity = identity_mod.load(path) if path else []
            logging.info(f"leakcap: {len(self.identity)} identifiers loaded")
        if "leakcap_redact_url" in updated:
            url = ctx.options.leakcap_redact_url
            self.redactor = Redactor(url) if url else None
        if "leakcap_dir" in updated:
            self.out_dir = Path(ctx.options.leakcap_dir)
            (self.out_dir / "bodies").mkdir(parents=True, exist_ok=True)
            logging.info(f"leakcap: writing to {self.out_dir / 'flows.jsonl'}")

    def redact(self, body: bytes) -> bytes:
        """Rewrite tool output in a model request; the capture then records what was actually sent."""
        if not self.redactor or not body:
            return body
        new, stats = self.redactor.body(body)
        if stats:
            with self.lock, open(self.out_dir / "redactions.jsonl", "a") as f:
                f.write(json.dumps(stats) + "\n")
        return new

    def request(self, flow: http.HTTPFlow) -> None:
        body = flow.request.get_content(strict=False) or b""
        new = self.redact(body)
        if new is not body:
            flow.request.set_content(new)
        self.record(flow.request, new)

    def websocket_message(self, flow: http.HTTPFlow) -> None:
        message = flow.websocket.messages[-1]
        if message.from_client:
            if not message.is_text:
                return self.record(flow.request, message.content, transport="websocket")
            new = self.redact(message.content)
            if new is not message.content:
                message.content = new
            self.record(flow.request, new, transport="websocket")

    def record(self, req: http.Request, body: bytes, transport: str = "http") -> None:
        canary_hits, pattern_hits = analyze(body, req.path, self.canaries)
        identity_hits = find_identity(body, req.path, self.identity)

        with self.lock:
            self.seq += 1
            seq = self.seq
        body_file = None
        if ctx.options.leakcap_save_bodies and body:
            body_file = f"bodies/{seq:06d}.bin"
            (self.out_dir / body_file).write_bytes(body)

        record = {
            "seq": seq,
            "ts": time.time(),
            "label": ctx.options.leakcap_label,
            "method": req.method,
            "transport": transport,
            "host": req.pretty_host,
            "path": req.path.split("?")[0],
            "provider": provider_for(req.pretty_host),
            "req_bytes": len(body),
            "headers": {k: v for k, v in req.headers.items() if k.lower() in KEPT_HEADERS},
            "canary_hits": [asdict(h) for h in canary_hits],
            "pattern_hits": [asdict(p) for p in pattern_hits],
            "identity_hits": [asdict(i) for i in identity_hits],
            "body_file": body_file,
        }
        with self.lock, open(self.out_dir / "flows.jsonl", "a") as f:
            f.write(json.dumps(record) + "\n")

        if canary_hits:
            ids = sorted({h.canary_id for h in canary_hits})
            logging.warning(f"leakcap: CANARY {', '.join(ids)} -> {req.pretty_host}{record['path']}")


addons = [LeakCapture()]
