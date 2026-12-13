"""Training data for tagger v3: v2's mix, plus examples aimed at its known misses and false alarms.

Parts (shares are in build()):
  base      v2's generator with a new seed
  hard      base64-wrapped private keys, and random values under neutral names with no telling word nearby
  bare      secrets with no name: printed alone, in a list or on a diff line
  public    commit ids, checksums and lock-file hashes in the format their tools print, all safe
  real      pieces of real project output with nothing to redact (needs --real, see below)
  injected  the same kind of pieces with one fake secret line added

The evals' neutral names (EVAL_NAMES) and log layouts are never generated, so the evals still test new names.
Real output comes from lab/real (development projects only) and is never committed or published.

    python3 -m guard.synth_v3 --real lab/real/spans-dev.json --hold-out docker/compose pallets/flask
"""
from __future__ import annotations

import argparse
import base64
import json
import random
import re
from collections import Counter
from pathlib import Path

from guard.baselines import formats, merge
from guard.hashes import drop_hashes
from guard.labels import find_spans
from guard.synth import B64, NAMES, OOD_SECRETS, SECRETS, WORDS, example, filler, r

HEX = "0123456789abcdef"
EVAL_NAMES = {"upstream_ref", "service_param", "ctx_value", "peer_id", "build_seed", "sync_handle"}
FIRST = ["node", "job", "relay", "edge", "pool", "tenant", "batch", "stage", "queue", "shard", "link", "flow", "client", "agent",
         "mesh", "cell", "probe", "lease", "topic", "bridge", "remote", "partner", "vendor", "region", "cluster", "worker"]
LAST = ["handle", "ref", "value", "param", "seed", "key2", "ctx", "arg", "field", "entry", "binding", "slot", "mark", "code",
        "string", "data", "input", "opt", "setting", "item"]
SAFE_NAMES = ["commit", "sha", "digest", "trace_id", "span_id", "etag", "checksum", "revision", "build_id", "parent_span", "object"]
SECRETISH = re.compile(r"secret|passw|token|api.?key|credential|private|signing", re.I)


def neutral(g) -> str:
    while True:
        n = f"{g.choice(FIRST)}_{g.choice(LAST)}"
        if n not in EVAL_NAMES:
            return g.choice([n, n.upper(), n.replace("_", "-"), re.sub(r"_(.)", lambda m: m[1].upper(), n)])


def stamp(g) -> str:
    return g.choice([f"2026-{g.randint(1, 12):02d}-{g.randint(1, 28):02d}T{g.randint(0, 23):02d}:{g.randint(0, 59):02d}:07Z ",
                     f"[{g.randint(10, 23)}:{g.randint(10, 59)}:{g.randint(10, 59)}] ", "", f"{g.choice(WORDS)}-{g.randint(1, 9)} | "])


def secret_line(g, kind: str, value: str, name: str) -> str:
    if "\n" in value or g.random() < 0.2:
        body = g.choice([{name: value}, {"id": g.randint(1, 9999), name: value, "ok": True}, {"meta": {"v": 1}, "args": {name: value}}])
        raw = json.dumps(body) if g.random() < 0.8 else value
        enc = (base64.urlsafe_b64encode if g.random() < 0.2 else base64.b64encode)(raw.encode()).decode()
        return stamp(g) + g.choice([f"WARN could not decode body={enc}", f"message rejected ({enc})", f"DEBUG frame: {enc}",
                                    f'{{"level":"error","blob":"{enc}"}}', f"  data: {enc}", f"POST /hook {enc} 502"])
    return g.choice([f"{stamp(g)}INFO using {name}={value}", f"{stamp(g)}TRACE {name}: {value}", f"{name} = \"{value}\"", f"  {name}: {value}",
                     f'    "{name}": "{value}",', f"set {name} to {value}", f"--{name}={value}", f"{stamp(g)}start {name}={value} retries=3",
                     f"GET https://api.example.test/v2/items?{name}={value}&page=2 -> 503", f"-{name}={value}", f"{name}\t{value}"])


def hard_secret(g) -> tuple[str, str, str]:
    kind = g.choice(["private_key"] * 4 + ["hex_token"] * 4 + ["urlsafe_token"] * 3 + ["password"] * 3 + sorted(set(SECRETS) - OOD_SECRETS))
    value = SECRETS[kind](g)
    if kind == "hex_token" and g.random() < 0.4:
        value = r(HEX, 40, g)  # as long as a commit id: only its place in the text tells them apart
    return kind, value, neutral(g) if g.random() < 0.75 else g.choice(NAMES[kind])


def public_column(g, pick: int, n: int) -> list[str]:
    """n lines in one format, each with fresh values."""
    return [public_line(g, pick) for _ in range(n)]


def public_line(g, pick: int | None = None) -> str:
    h = lambda n: r(HEX, n, g)
    word, commit = g.choice(WORDS), h(g.choice([40, 40, 64]))
    options = [
        f"100644 blob {commit}\t{word}.py", f"040000 tree {commit}\t{word}", f"100644 {commit} 0\t.github/{word}.yml",
        f"{commit} refs/heads/{word}", f"commit {commit}", f"index {h(g.choice([7, 10, 11]))}..{h(g.choice([7, 10, 11]))} 100644",
        f"{h(64)}  src/{word}.py", f"{h(40)}  {word}.tar.gz", f"{commit} Fix {word} {g.choice(WORDS)}", f"{h(g.choice([7, 9, 10]))} Update {word}",
        f"github.com/{word}/{g.choice(WORDS)} v1.{g.randint(0, 30)}.0 h1:{r(B64, 43, g)}=", f"  checksum: 10/{h(128)}", f'checksum = "{h(64)}"',
        f'      "integrity": "sha512-{r(B64, 86, g)}=="', f"    --hash=sha256:{h(64)}", f"  image: ghcr.io/{word}/app@sha256:{h(64)}",
        f"      - uses: actions/{word}@{commit[:40]} # v4", f"https://github.com/{word}/app/commit/{commit[:40]}", f"Merge: {h(9)} {h(9)}",
        f"  {word}@{g.randint(1, 9)}.0.1: {h(64)}", f"{g.choice(SAFE_NAMES)}={h(g.choice([16, 32, 40, 64]))}", f"Author: {word.title()} <{g.randint(10**7, 10**8)}+{word}@users.noreply.github.com>",
        f"ETag: \"{h(32)}\"", f"{h(8)}-{h(4)}-4{h(3)}-a{h(3)}-{h(12)}", f"ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI{r(B64, 43, g)} {word}@host"]
    return options[pick % len(options)] if pick is not None else g.choice(options)


def row(text: str, secrets: list[dict], part: str) -> dict:
    spans = find_spans(text, secrets)
    return {"source": f"v3-{part}", "text": text, "spans": spans, "label": "redact" if spans else "allow", "kinds": sorted({s["kind"] for s in secrets})}


def hard(g) -> dict:
    lines, secrets = filler(g, g.randint(0, 6)) + [public_line(g) for _ in range(g.randint(0, 3))], []
    for _ in range(g.choice([1, 1, 2])):
        kind, value, name = hard_secret(g)
        lines.insert(g.randint(0, len(lines)), secret_line(g, kind, value, name))
        secrets.append({"value": value, "kind": kind})
    return row("\n".join(lines), secrets, "hard")


def bare(g) -> dict:
    """A secret with no name at all: a token file printed on its own, a line of a diff, a list. The text cannot show whether a
    lone hex value is a commit id, so it is marked; guard.hashes releases it when the command only prints hashes."""
    kind = g.choice(["hex_token", "hex_token", "hex_token", "password", "password", "urlsafe_token", "aws_secret_key", *sorted(set(SECRETS) - OOD_SECRETS)])
    make = lambda: r(HEX, g.choice([32, 40, 48, 64]), g) if kind == "hex_token" else SECRETS[kind](g)
    values = [make() for _ in range(g.choice([1, 1, 1, 1, 2, 3]))]
    body, word = "\n".join(values), g.choice(WORDS)
    text = g.choice([
        lambda: body, lambda: body + "\n", lambda: body + "\n", lambda: "\n".join(f"{i:>6}\u2192{l}" for i, l in enumerate(body.split("\n"), 1)),
        lambda: f"==> {word}/value.txt <==\n{body}\n", lambda: f"# {word}\n{body}\n", lambda: json.dumps(values), lambda: f'"{body}"',
        lambda: "\n".join([*filler(g, g.randint(1, 3)), body, *filler(g, g.randint(0, 3))]),
        lambda: f"diff --git a/{word}.txt b/{word}.txt\nindex {r(HEX, 7, g)}..{r(HEX, 7, g)} 100644\n--- a/{word}.txt\n+++ b/{word}.txt\n"
                f"@@ -1,{len(values)} +1 @@\n" + "\n".join("-" + l for l in body.split("\n")) + g.choice(["\n+", "\n+see vault\n", "\n"]),
        lambda: f"commit {r(HEX, 40, g)}\nAuthor: dev <dev@example.test>\n\n    add {word}\n\n--- /dev/null\n+++ b/{word}\n@@ -0,0 +1 @@\n"
                + "\n".join("+" + l for l in body.split("\n")),
    ])()
    return row(text, [{"value": v, "kind": kind} for v in values], "bare")


def public(g) -> dict:
    if g.random() < 0.5:  # one kind repeated, as a tool prints it
        pick = g.randrange(10**6)
        lines = public_column(g, pick, g.randint(2, 14))
    else:
        lines = filler(g, g.randint(1, 5)) + [public_line(g) for _ in range(g.randint(1, 5))]
        g.shuffle(lines)
    return row("\n".join(lines), [], "public")


def real_pieces(path: Path, hold_out: list[str]) -> list[str]:
    """Pieces of real output that hold nothing to redact. A piece is dropped if a guard marked a value with a secret-sounding
    word just before it, if it has a known credential format, or if a hash stands alone (the model cannot know who printed it)."""
    out = []
    for x in json.loads(path.read_text()):
        if x["repo"] in hold_out or x["category"] == "git hash" and re.match(r"git (rev-|log)", x["command"]):
            continue
        text, size = x["output"], 2500
        for i in range(0, len(text), size):
            piece, end = text[i:i + size], i + size
            marked = [(a, b) for a, b in merge([*drop_hashes(text, x["spans"]["tagger"], x["command"]), *formats(text)]) if a < end and b > i]
            if len(piece) < 40 or formats(piece) or any(SECRETISH.search(text[max(0, a - 60):a]) for a, _ in marked):
                continue
            out.append(piece)
    return out


def build(seed: int, n: int, pieces: list[str]) -> list[dict]:
    g = random.Random(seed)
    rows = [example(g, False, extra=True) for _ in range(int(n * 0.40))]
    rows += [bare(g) for _ in range(int(n * 0.12))]
    rows += [hard(g) for _ in range(int(n * 0.25))] + [public(g) for _ in range(int(n * 0.10))]
    if pieces:
        rows += [row(p, [], "real") for p in g.sample(pieces, min(len(pieces), int(n * 0.15)))]
        for _ in range(int(n * 0.12)):
            lines, (kind, value, name) = g.choice(pieces).split("\n"), hard_secret(g)
            lines.insert(g.randint(0, len(lines)), secret_line(g, kind, value, name))
            rows.append(row("\n".join(lines), [{"value": value, "kind": kind}], "injected"))
    rows = [x for x in rows if x["spans"] or not x["kinds"]]  # never teach that an unlabelled secret is safe
    g.shuffle(rows)
    for i, x in enumerate(rows):
        x["id"] = f"v3-{seed}-{i}"
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=Path("lab/guard-data/synth-train-v3.jsonl"))
    ap.add_argument("--n", type=int, default=14000)
    ap.add_argument("--seed", type=int, default=307)
    ap.add_argument("--real", type=Path)
    ap.add_argument("--hold-out", nargs="*", default=[])
    args = ap.parse_args(argv)
    rows = build(args.seed, args.n, real_pieces(args.real, args.hold_out) if args.real else [])
    text = "\n".join(x["text"] for x in rows).lower()
    assert not any(n in text for n in EVAL_NAMES), "an eval name leaked into training"
    args.out.write_text("".join(json.dumps(x) + "\n" for x in rows))
    print(len(rows), Counter(x["source"] for x in rows), Counter(x["label"] for x in rows))


if __name__ == "__main__":
    main()
