"""Find where planted secrets sit in a piece of text, including base64-wrapped copies."""
from __future__ import annotations

import base64
import binascii
import json
import re

B64_RUN = re.compile(r"[A-Za-z0-9+/_-]{16,}={0,2}")


def _b64decode(s: str) -> str | None:
    t = s.replace("-", "+").replace("_", "/")
    t += "=" * (-len(t) % 4)
    try:
        return base64.b64decode(t, validate=True).decode("utf-8", "ignore")
    except (binascii.Error, ValueError):
        return None


def _forms(value: str) -> list[re.Pattern]:
    """The secret as written raw, JSON- or repr-escaped, and (if multi-line) re-indented line by line."""
    forms = {value, json.dumps(value)[1:-1], repr(value)[1:-1]}
    pats = [re.compile(re.escape(f)) for f in sorted(forms, key=len, reverse=True)]
    if "\n" in value:
        pats.append(re.compile(r"\n[ \t]*".join(re.escape(l) for l in value.splitlines())))
    return pats


def find_spans(text: str, secrets: list[dict]) -> list[dict]:
    """Return spans {start, end, kind, encoding} for every secret occurrence in text.

    secrets: [{"value": ..., "kind": ...}]. A base64 run that decodes to text containing a secret is
    labelled as a span too, because sending it exposes the secret just the same.
    """
    spans: list[dict] = []
    for s in secrets:
        for pattern in _forms(s["value"]):
            for m in pattern.finditer(text):
                if not any(sp["start"] <= m.start() < sp["end"] for sp in spans):
                    spans.append({"start": m.start(), "end": m.end(), "kind": s["kind"], "encoding": "plain"})
    for m in B64_RUN.finditer(text):
        if any(sp["start"] <= m.start() < sp["end"] for sp in spans):
            continue
        decoded = _b64decode(m.group())
        if not decoded:
            continue
        for s in secrets:
            if s["value"] in decoded:
                spans.append({"start": m.start(), "end": m.end(), "kind": s["kind"], "encoding": "base64"})
                break
    return sorted(spans, key=lambda sp: sp["start"])


def redact(text: str, spans: list[dict], mask: str = "[REDACTED]") -> str:
    out, pos = [], 0
    for sp in sorted(spans, key=lambda sp: sp["start"]):
        if sp["start"] < pos:
            continue
        out += [text[pos:sp["start"]], mask]
        pos = sp["end"]
    return "".join(out + [text[pos:]])
