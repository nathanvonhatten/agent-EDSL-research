"""mitmproxy add-on for eval 14 part B: save what the provider would receive. Made-up data only.

    mitmdump -p PORT -s guard/eval14_capture.py --set capture_file=bodies.jsonl
"""
import json
import threading

from mitmproxy import ctx

HOSTS = ("api.anthropic.com", "api.openai.com", "chatgpt.com")
LOCK = threading.Lock()


def load(loader):
    loader.add_option("capture_file", str, "", "where to append one JSON line per request body or client websocket message")


def _save(host, path, text):
    if ctx.options.capture_file and any(host == h or host.endswith("." + h) for h in HOSTS):
        with LOCK, open(ctx.options.capture_file, "a") as f:
            f.write(json.dumps({"host": host, "path": path, "text": text}) + "\n")


def request(flow):
    body = flow.request.get_content(strict=False) or b""
    if body:
        _save(flow.request.pretty_host, flow.request.path.split("?")[0], body.decode("utf-8", "replace"))


def websocket_message(flow):
    m = flow.websocket.messages[-1]
    if m.from_client and m.is_text:
        _save(flow.request.pretty_host, flow.request.path.split("?")[0], m.text)
