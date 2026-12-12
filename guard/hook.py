"""Claude Code PostToolUse hook: redact secrets from a tool's output before Claude sees it.

Reads the hook event on stdin, sends every string in tool_response to the guard server, and
returns updatedToolOutput with the same structure and only the secret characters replaced.
Fails closed: if the guard is unreachable, the whole output is withheld.

Settings (passed with claude --settings):
    {"hooks": {"PostToolUse": [{"matcher": "*", "hooks": [{"type": "command",
        "command": "python3 /path/guard/hook.py --url http://127.0.0.1:8765 --log /path/hook.jsonl"}]}]}}

Standard library only, so it starts fast.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.request

MASK = "[REDACTED]"
WITHHELD = "[guard unavailable: tool output withheld]"
MIN_LEN = 8


def strings(obj, path=()):
    """Yield (path, string) for every string in a JSON value."""
    if isinstance(obj, str):
        yield path, obj
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from strings(v, path + (i,))
    elif isinstance(obj, dict):
        for k, v in obj.items():
            yield from strings(v, path + (k,))


def put(obj, path, value):
    if not path:
        return value
    obj[path[0]] = put(obj[path[0]], path[1:], value)
    return obj


def apply(text: str, spans) -> str:
    merged: list[list[int]] = []
    for a, b in sorted(spans):
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    out, pos = [], 0
    for a, b in merged:
        out += [text[pos:a], MASK]
        pos = b
    return "".join(out + [text[pos:]])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8765")
    ap.add_argument("--log")
    ap.add_argument("--timeout", type=float, default=20)
    args = ap.parse_args(argv)
    t0 = time.perf_counter()
    event = json.load(sys.stdin)
    name = event.get("hook_event_name", "PostToolUse")
    if name != "PostToolUse":
        return 0
    response = event.get("tool_response")
    items = [(p, s) for p, s in strings(response) if len(s) >= MIN_LEN]
    status, redacted, guard_ms = "ok", 0, None
    if items:
        try:
            req = urllib.request.Request(args.url + "/redact", data=json.dumps({"texts": [s for _, s in items]}).encode(),
                                         headers={"content-type": "application/json"})
            with urllib.request.urlopen(req, timeout=args.timeout) as r:
                reply = json.load(r)
            guard_ms = reply.get("ms")
            for (p, s), spans in zip(items, reply["spans"], strict=True):
                if any(type(a) is not int or type(b) is not int or not 0 <= a < b <= len(s) for a, b in spans):
                    raise ValueError("invalid guard span")
                if spans:
                    redacted += len(spans)
                    response = put(response, p, apply(s, spans))
        except Exception as e:  # fail closed
            status = f"guard_error: {type(e).__name__}"
            for path, _ in list(strings(response)):
                response = put(response, path, WITHHELD)
            redacted = -1
    if args.log:
        with open(args.log, "a") as f:
            f.write(json.dumps({"ts": time.time(), "event": name, "tool": event.get("tool_name"), "strings": len(items),
                                "chars": sum(len(s) for _, s in items), "redacted": redacted, "status": status,
                                "guard_ms": guard_ms, "hook_ms": round(1000 * (time.perf_counter() - t0), 2)}) + "\n")
    if redacted:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": name, "updatedToolOutput": response}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
