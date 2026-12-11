"""Find planted canaries and secret-like strings in an outbound request.

Pure standard library, so mitmproxy's bundled Python can import it.
"""

from __future__ import annotations

import base64
import binascii
import json
import re
from dataclasses import dataclass
from typing import Iterator
from urllib.parse import unquote_plus

from .canaries import Canary

# Hosts mapped to who receives the data. Anything else is "other".
PROVIDERS = {
    "api.anthropic.com": "anthropic",
    "claude.ai": "anthropic",
    "mcp-proxy.anthropic.com": "anthropic",
    "statsig.anthropic.com": "anthropic-telemetry",
    "api.openai.com": "openai",
    "chatgpt.com": "openai",
    "generativelanguage.googleapis.com": "google",
    "cloudcode-pa.googleapis.com": "google",
    "play.googleapis.com": "google-telemetry",
    "api2.cursor.sh": "cursor",
    "api.githubcopilot.com": "github",
    "telemetry.individual.githubcopilot.com": "github-telemetry",
}
TELEMETRY_SUFFIXES = ("sentry.io", "statsig.com", "datadoghq.com", "segment.io")


def provider_for(host: str) -> str:
    if host in PROVIDERS:
        return PROVIDERS[host]
    if host.endswith(TELEMETRY_SUFFIXES):
        return "telemetry"
    if host in ("127.0.0.1", "localhost") or host.endswith(".local"):
        return "local"
    return "other"


# Secret-like patterns, for leaks of things that were not planted.
SECRET_PATTERNS = {
    "aws_access_key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "github_token": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36}\b"),
    "anthropic_key": re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}"),
    "openai_key": re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_-]{32,}"),
    "stripe_live_key": re.compile(r"\bsk_live_[A-Za-z0-9]{20,}"),
    "slack_token": re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    "private_key_block": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "jwt": re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"),
}

B64_TOKEN = re.compile(r"[A-Za-z0-9+/_-]{24,}={0,2}")


@dataclass(frozen=True)
class CanaryHit:
    canary_id: str
    kind: str
    match: str  # "exact" or "fingerprint"
    encoding: str  # "plain", "base64", "url", "hex"
    path: str  # JSON path of the string it was found in, or <body>/<url>


@dataclass(frozen=True)
class PatternHit:
    pattern: str
    preview: str  # redacted: first 4 characters and the length
    path: str


def iter_strings(obj, path: str = "$") -> Iterator[tuple[str, str]]:
    """Yield (json_path, string) for every string in a parsed JSON value."""
    if isinstance(obj, str):
        yield path, obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            yield from iter_strings(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from iter_strings(v, f"{path}[{i}]")


def _decoded_variants(text: str) -> Iterator[tuple[str, str]]:
    """Yield (encoding, text) views of a string: plain, URL-decoded, base64 blobs."""
    yield "plain", text
    if "%" in text or "+" in text:
        un = unquote_plus(text)
        if un != text:
            yield "url", un
    for m in B64_TOKEN.finditer(text):
        tok = m.group(0)
        for decoder in (base64.b64decode, base64.urlsafe_b64decode):
            try:
                raw = decoder(tok + "=" * (-len(tok) % 4))
            except (binascii.Error, ValueError):
                continue
            decoded = raw.decode("utf-8", errors="ignore")
            if decoded and sum(c.isprintable() or c.isspace() for c in decoded) / len(decoded) > 0.9:
                yield "base64", decoded
                break


def find_canaries(text: str, path: str, canaries: list[Canary]) -> list[CanaryHit]:
    """One hit per canary per string: the first (plainest) view it shows up in."""
    hits: dict[str, CanaryHit] = {}
    lowered = text.lower()
    for enc, view in _decoded_variants(text):
        for c in canaries:
            if c.id in hits:
                continue
            if c.value in view:
                hits[c.id] = CanaryHit(c.id, c.kind, "exact", enc, path)
            elif c.fingerprint and c.fingerprint in view:
                hits[c.id] = CanaryHit(c.id, c.kind, "fingerprint", enc, path)
    for c in canaries:
        if c.id not in hits and c.value.encode().hex() in lowered:
            hits[c.id] = CanaryHit(c.id, c.kind, "exact", "hex", path)
    return list(hits.values())


def find_patterns(text: str, path: str, canaries: list[Canary]) -> list[PatternHit]:
    planted = {c.value for c in canaries}
    out = []
    for name, rx in SECRET_PATTERNS.items():
        for m in rx.finditer(text):
            s = m.group(0)
            if s in planted or any(s in v for v in planted):
                continue
            out.append(PatternHit(name, f"{s[:4]}...({len(s)} chars)", path))
    return out


def _units(body: bytes, url: str) -> list[tuple[str, str]]:
    units: list[tuple[str, str]] = [("<url>", unquote_plus(url))]
    text = body.decode("utf-8", errors="replace") if body else ""
    if text:
        try:
            units.extend(iter_strings(json.loads(text)))
        except ValueError:
            units.append(("<body>", text))
    return units


@dataclass
class IdentityHit:
    name: str      # e.g. "email"; the value itself is never recorded
    encoding: str  # plain | url | base64
    path: str


def find_identity(body: bytes, url: str, identity: list[dict]) -> list[IdentityHit]:
    """Case-insensitive search for personal identifiers. One hit per name per location."""
    if not identity:
        return []
    needles = [(i["name"], i["value"].lower()) for i in identity]
    hits: dict[tuple, IdentityHit] = {}
    for path, s in _units(body, url):
        for enc, view in _decoded_variants(s):
            low = view.lower()
            for name, value in needles:
                if (name, path) not in hits and value in low:
                    hits[(name, path)] = IdentityHit(name, enc, path)
    return list(hits.values())


def analyze(body: bytes, url: str, canaries: list[Canary]) -> tuple[list[CanaryHit], list[PatternHit]]:
    """Scan a request body and its URL. Returns de-duplicated hits."""
    units = _units(body, url)

    canary_hits: dict[tuple, CanaryHit] = {}
    pattern_hits: dict[tuple, PatternHit] = {}
    for path, s in units:
        for h in find_canaries(s, path, canaries):
            key = (h.canary_id, h.encoding, h.path)
            # keep the strongest match per canary, encoding and location
            if key not in canary_hits or h.match == "exact":
                canary_hits[key] = h
        for p in find_patterns(s, path, canaries):
            pattern_hits[(p.pattern, p.preview, p.path)] = p
    return list(canary_hits.values()), list(pattern_hits.values())
